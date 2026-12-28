def browse_command_tree(profile: Path, branch: str = '', phase: str = '', aircraft: str = '', limit: int = 24, *, enabled_sims: tuple[str, ...] = ('dcs', 'bms', 'nuclear_option')) -> dict[str, Any]:
    cap = max(1, min(30, int(limit)))
    ac = sess = ''
    rows: list[dict[str, Any]] = []
    err: Exception | None = None
    if 'dcs' in enabled_sims:
        try:
            if aircraft.strip():
                ctx = resolve_aircraft(profile, aircraft)
                ac, sess = ctx['aircraft'], ctx['session']
            else:
                st = identity(profile)
                ac, sess = st['aircraft'], st['session']
            all_tools = list(commands(profile, ac))
            keymap = load_keybind_map(profile, ac)
            rows = [describe(t, keymap.get(' '.join(t.label.lower().split())) or ()) for t in all_tools]
        except (DcsctlError, OSError) as exc:
            ac = sess = ''
            rows = []
            err = exc
    if not ac or sess in ('', 'offline'):
        opt_sims = tuple(s for s in ('bms', 'nuclear_option') if s in enabled_sims)
        req = aircraft.strip()
        opt = sim_registry.list_active_sim_controls(opt_sims, '', 400, aircraft=req) if opt_sims else None
        opt_ok = opt is not None and (not req or normalize_aircraft(str(opt['aircraft'])) == normalize_aircraft(req) or str(opt['aircraft']).strip().lower() == req.lower())
        if opt_ok and opt is not None:
            ac, sess, rows = str(opt['aircraft']), str(opt['session']), list(opt.get('commands', []))
        elif not ac:
            if err is not None:
                raise err
            raise DcsctlError('No active simulator session is available to browse controls.')
    pairs = [(str(r.get('label', '')), str(r.get('category', ''))) for r in rows]
    branches = [b.model_dump() for b in list_command_branches(pairs, phase)]
    if not branch.strip():
        return {'aircraft': ac, 'session': sess, 'branches': branches}
    bid, hit = commands_in_branch(rows, branch, cap)
    if bid is None:
        return {'aircraft': ac, 'session': sess, 'branch': None, 'error': f'Unknown command branch: {branch!r}.', 'branches': branches}
    total_in_branch = next((int(b['count']) for b in branches if b['branch_id'] == bid), len(hit))
    return {'aircraft': ac, 'session': sess, 'branch': bid, 'total': total_in_branch, 'commands': hit}
