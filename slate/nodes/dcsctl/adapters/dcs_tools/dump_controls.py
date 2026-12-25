def dump_controls(profile: Path, aircraft: str, destination: Path | None = None) -> dict[str, Any]:
    target = normalize_aircraft(aircraft)
    if not target:
        raise InvalidInputError('Aircraft name is required.')
    entries = control_entries(profile, target)
    payload = {
        'aircraft': target,
        'total': len(entries),
        'bound_total': sum(1 for e in entries if e.bindings),
        'controls': [e.model_dump(mode='json') for e in entries]
    }
    if destination is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(payload, indent=2), encoding='utf-8')
    return payload
