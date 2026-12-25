def stage_destructive(  # noqa: PLR0913, PLR0917
    conversation_id: str,
    command_id: str,
    aircraft: str,
    session: str,
    label: str,
    value: Any = None,
) -> str:
    with _CONFIRM_LOCK:
        item = stage_confirmation(
            _PENDING_CONFIRMATIONS,
            conversation_id,
            command_id,
            aircraft,
            session,
            label,
            value,
        )
    val_note = "" if item.value is None else f" (value={item.value})"
    return f"CONFIRM REQUIRED (20s): {item.label}{val_note} on {item.aircraft}. Reply /confirm to execute, or /cancel to abort."
