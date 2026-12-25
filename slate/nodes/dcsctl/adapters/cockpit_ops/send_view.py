def send_view(settings: ChatSettings, name: str, stop: threading.Event) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    cid, label = resolve_view_command(name)
    profile = Path(settings.dcs_dir)
    state = dcs_tools.identity(profile)
    return native_commands.execute_view(
        profile, cid, label, True, stop, expected_session=state["session"]
    )
