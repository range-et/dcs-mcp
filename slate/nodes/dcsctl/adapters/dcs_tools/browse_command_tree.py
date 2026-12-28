def browse_command_tree(
    profile: Path,
    branch: str = "",
    phase: str = "",
    aircraft: str = "",
    limit: int = 24,
) -> dict[str, Any]:
    cap = max(1, min(30, int(limit)))
    try:
        if aircraft.strip():
            ctx = resolve_aircraft(profile, aircraft)
            ac, sess = ctx["aircraft"], ctx["session"]
        else:
            st = identity(profile)
            ac, sess = st["aircraft"], st["session"]
        all_tools = commands(profile, ac)
        keymap = load_keybind_map(profile, ac)
        rows: list[dict[str, Any]] = [
            describe(t, keymap.get(" ".join(t.label.lower().split())) or ())
            for t in all_tools
        ]
    except (DcsctlError, OSError):
        opt = sim_registry.list_active_sim_controls(("bms", "nuclear_option"), "", 400)
        if opt is None:
            raise
        ac, sess, rows = str(opt["aircraft"]), str(opt["session"]), list(opt.get("commands", []))
    pairs = [(str(r.get("label", "")), str(r.get("category", ""))) for r in rows]
    branches = [b.model_dump() for b in list_command_branches(pairs, phase)]
    if not branch.strip():
        return {"aircraft": ac, "session": sess, "branches": branches}
    bid, hit = commands_in_branch(rows, branch, cap)
    if bid is None:
        return {
            "aircraft": ac,
            "session": sess,
            "branch": None,
            "error": f"Unknown command branch: {branch!r}.",
            "branches": branches,
        }
    return {"aircraft": ac, "session": sess, "branch": bid, "total": len(hit), "commands": hit}
