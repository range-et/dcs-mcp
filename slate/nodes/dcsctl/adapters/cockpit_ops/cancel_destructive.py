def cancel_destructive(conversation_id: str) -> bool:
    with _CONFIRM_LOCK:
        return cancel_confirmation(_PENDING_CONFIRMATIONS, conversation_id)
