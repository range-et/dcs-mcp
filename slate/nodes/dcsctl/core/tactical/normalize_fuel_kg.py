def normalize_fuel_kg(raw_fuel: float | int | None, aircraft: str = "") -> float | None:
    if raw_fuel is None or isinstance(raw_fuel, bool):
        return None
    val = float(raw_fuel)
    if not math.isfinite(val) or val < 0.0:
        return None
    ac = aircraft.strip().lower()
    kg_aircraft = {
        'f-15c', 'a-10a', 'su-25', 'su-25t', 'su-27', 'su-33',
        'j-11a', 'mig-29a', 'mig-29g', 'mig-29s', 'f-22a'
    }
    frac_aircraft = {
        'f-16c_50', 'fa-18c_hornet', 'f-14b', 'f-14a-135-gr', 'f-14bu',
        'p-51d', 'p-51d-30-na', 'tf-51d', 'a-4e-c', 'f-5e-3_fc',
        'f-86f_fc', 'mig-15bis_fc'
    }
    if ac in kg_aircraft:
        return val
    if ac in frac_aircraft:
        return None
    if 0.0 < val <= 5.0:
        return None
    return val
