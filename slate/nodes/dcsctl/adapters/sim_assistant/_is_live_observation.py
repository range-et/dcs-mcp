def _is_live_observation(tname: str, res: dict[str, Any]) -> bool:
    if tname != 'read_telemetry' or res.get('unavailable'):
        return False
    data = res.get('observed') or res.get('fields')
    if not isinstance(data, dict):
        return False
    return any(
        (not isinstance(v, dict) and v is not None) or
        (isinstance(v, dict) and not v.get('unavailable') and v.get('value') is not None)
        for v in data.values()
    )
