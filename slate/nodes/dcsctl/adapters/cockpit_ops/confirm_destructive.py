def confirm_destructive(
    settings: ChatSettings,
    conversation_id: str,
    stop: threading.Event,
) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    profile = Path(settings.dcs_dir)
    state = dcs_tools.identity(profile)
    with _CONFIRM_LOCK:
        item = consume_confirmation(_PENDING_CONFIRMATIONS, conversation_id, state["session"])
    if item is None:
        return "No pending confirmation (none staged or expired)."
    return dcs_tools.execute(
        settings, item.command_id, item.value, item.aircraft, item.session, stop, user_text=""
    )
