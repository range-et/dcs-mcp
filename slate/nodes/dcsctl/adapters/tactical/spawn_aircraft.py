def spawn_aircraft(profile: Path, aircraft: str, side: str = "hostile", distance_nm: float = 5.0) -> str:
    key = re.sub('[^a-z0-9]', '', aircraft.lower())
    type_name = SPAWN_TYPES.get(key, '')
    if not type_name:
        raise InvalidInputError(
            f'Cannot spawn {aircraft!r}. Choose one of: ' +
            ', '.join(sorted(set(SPAWN_TYPES.values()))) + '.'
        )
    if side not in ('hostile', 'friendly'):
        raise InvalidInputError('Spawn side must be hostile or friendly.')
    if not 0.5 <= distance_nm <= 20:
        raise InvalidInputError('Spawn distance must be 0.5 to 20 nm.')
    meters = round(distance_nm * 1852)
    before = runtime.bridge_status(profile)
    seq = runtime.send_request(profile, f'spawn {type_name},{side},{meters}',
                               expected_session=before.get('session', '') or None)
    ready = runtime.wait_for(
        lambda: int(runtime.bridge_status(profile).get('request_seq', '0') or '0') >= seq,
        timeout=3.0, interval=0.1
    )
    if not ready:
        raise DcsctlError('Timed out waiting for DCS to spawn the aircraft.')
    last = runtime.bridge_status(profile).get('last', '')
    if not last.startswith('spawned '):
        raise DcsctlError(f"DCS refused the spawn: {last or 'no reply'}.")
    return f'Spawned a {side} {type_name} {distance_nm:g} nm ahead as {last[8:]}.'
