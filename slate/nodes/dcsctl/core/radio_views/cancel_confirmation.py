def cancel_confirmation(
    store: dict[tuple[str, str], PendingConfirmation],
    conversation_id: str,
) -> bool:
    keys = [k for k in store if k[0] == conversation_id]
    for k in keys:
        del store[k]
    return bool(keys)
