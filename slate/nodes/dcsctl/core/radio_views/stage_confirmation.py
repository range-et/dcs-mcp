def stage_confirmation(  # noqa: PLR0913, PLR0917
    store: dict[tuple[str, str], PendingConfirmation],
    conversation_id: str,
    command_id: str,
    aircraft: str,
    session: str,
    label: str,
    value: Any = None,
    ttl_s: float = DEFAULT_CONFIRM_TTL_S,
    now: float | None = None,
) -> PendingConfirmation:
    ts = time.monotonic() if now is None else now
    for k in [k for k, v in store.items() if v.expires_at <= ts]:
        del store[k]
    if len(store) >= 64:
        del store[next(iter(store))]
    item = PendingConfirmation(
        command_id=command_id,
        aircraft=aircraft,
        session=session,
        label=label,
        value=value,
        expires_at=ts + ttl_s,
    )
    store[(conversation_id, session)] = item
    return item
