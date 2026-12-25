def _backseater_slash(  # noqa: PLR0913
    profile: Path,
    aircraft: str,
    head: str,
    tail: str,
    *,
    chat_key: tuple[str, str] = ("", ""),
    session: str = "",
    state: dict[str, Any] | None = None,
    store: ChatStore | None = None,
    chat: str = "",
    stop: threading.Event | None = None,
) -> str | None:
    if head == "status" and state is not None:
        return json.dumps(state, ensure_ascii=False, indent=2)
    if head == "telemetry":
        return json.dumps(dcs_tools.telemetry_fields(profile, tail), ensure_ascii=False, indent=2)
    if head == "read":
        return json.dumps(dcs_tools.observe(profile, tail.split()), ensure_ascii=False, indent=2)
    if store is not None and stop is not None:
        res = _ops_slash(store, profile, chat, head, tail, stop)
        if res is not None:
            return res
    if head == "coach":
        return _coach_slash(profile, chat_key, aircraft, session, tail)
    if head in ("where", "highlight"):
        if not tail:
            return "Usage: /where <switch name> (e.g. /where battery switch)"
        try:
            install_root = Path(runtime.find_install().path)
        except (DcsctlError, OSError):
            install_root = profile
        switches = highlight.load_aircraft_clickable(install_root, aircraft, profile)
        if not switches:
            return f"{aircraft} has no clickable 3D switches; try /bindings {tail}."
        matches = find_clickable_switch(switches, tail, limit=1)
        if not matches:
            return f"No 3D switch matching '{tail}' in {aircraft}."
        sw = matches[0]
        highlight.send_highlight(profile, 1, sw.element_name)
        return f"Boxed {sw.hint} ({sw.element_name}) in 3D cockpit. Use /unhighlight to clear."
    if head == "unhighlight":
        highlight.clear_highlight(profile, 1)
        return "Cleared 3D cockpit highlight."
    if head in ("picture", "divert"):
        return str(dcs_tools.tactical_brief(profile, head)["summary"])
    return None
