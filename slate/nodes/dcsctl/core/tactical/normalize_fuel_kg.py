def normalize_fuel_kg(raw_fuel: float | int | None) -> float | None:
    if raw_fuel is None or isinstance(raw_fuel, bool):
        return None
    val = float(raw_fuel)
    if not math.isfinite(val) or val <= 5.0:
        return None
    return val
