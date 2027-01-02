def send_jester(settings: ChatSettings, action: str, stop: threading.Event) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    profile = Path(settings.dcs_dir)
    state = dcs_tools.identity(profile)
    ac = state["aircraft"]
    key = "_".join(action.strip().lower().replace("-", " ").split())
    if ac.startswith("F-14") and key in JESTER_BIND_ACTIONS:
        target_name = JESTER_BIND_ACTIONS[key].lower()
        match = next(
            (t for t in dcs_tools.commands(profile, ac) if not t.unavailable and t.label.lower() == target_name),
            None,
        )
        if match is not None:
            return dcs_tools.execute(settings, dcs_tools.command_id(match), None, ac, state["session"], stop)
    cid, value, _label = resolve_jester_action(ac, action)
    return native_commands.execute_jester(
        profile, ac, cid, value, True, stop, expected_session=state["session"]
    )
