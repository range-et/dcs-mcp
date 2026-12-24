def evaluate_telemetry_check(expr: str, telemetry: dict[str, float | int | str | bool]) -> bool:
    cleaned = expr.strip()
    match = _CHECK_RE.fullmatch(cleaned)
    if not match:
        return cleaned in telemetry and bool(telemetry[cleaned])
    key, op, raw_num = match.group(1), match.group(2), match.group(3)
    if key not in telemetry:
        return False
    try:
        val = float(telemetry[key])
    except (TypeError, ValueError):
        return False
    target = float(raw_num)
    checks = {
        ">": val > target,
        ">=": val >= target,
        "<": val < target,
        "<=": val <= target,
        "==": val == target,
    }
    return checks[op]
