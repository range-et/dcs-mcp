def send_jester(settings: ChatSettings, action: str, stop: threading.Event) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    profile = Path(settings.dcs_dir)
    state = dcs_tools.identity(profile)
    cid, value, _label = resolve_jester_action(state["aircraft"], action)
    return native_commands.execute_jester(
        profile, state["aircraft"], cid, value, True, stop, expected_session=state["session"]
    )
