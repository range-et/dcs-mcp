def consume_confirmation(
    store: dict[tuple[str, str], PendingConfirmation],
    conversation_id: str,
    session: str,
    now: float | None = None,
) -> PendingConfirmation | None:
    ts = time.monotonic() if now is None else now
    item = store.pop((conversation_id, session), None)
    if item is None:
        return None
    if item.expires_at <= ts:
        return None
    return item
