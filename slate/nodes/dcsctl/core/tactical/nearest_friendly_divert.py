def nearest_friendly_divert(
    airbases: tuple[TacticalAirbase, ...],
    own_x: float,
    own_z: float,
    own_heading_deg: float,
    fuel_kg: float | None = None,
    fuel_burn_kg_per_nm: float = 4.5,
) -> dict[str, object] | None:
    if not airbases:
        return None
    best = min(airbases, key=lambda ab: (ab.x - own_x) ** 2 + (ab.z - own_z) ** 2)
    bra = compute_bra(own_x, own_z, own_heading_deg, best.x, best.y, best.z)
    delta = (float(bra["bearing_deg"]) - own_heading_deg + 540.0) % 360.0 - 180.0
    turn = "on nose" if abs(delta) < 10.0 else ("right" if delta > 0 else "left")
    needed = round(float(bra["range_nm"]) * fuel_burn_kg_per_nm, 1)
    enough = None if fuel_kg is None else fuel_kg >= needed
    return {"airbase": best.name, "bearing_deg": bra["bearing_deg"], "range_nm": bra["range_nm"], "turn": turn, "fuel_needed_kg": needed, "has_enough_fuel": enough}
