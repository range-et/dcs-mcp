def send_radio(settings: ChatSettings, steps: str, stop: threading.Event) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    ids = parse_radio_sequence(steps)
    profile = Path(settings.dcs_dir)
    state = dcs_tools.identity(profile)
    return native_commands.execute_radio_menu(
        profile, ids, True, stop, expected_session=state["session"]
    )
