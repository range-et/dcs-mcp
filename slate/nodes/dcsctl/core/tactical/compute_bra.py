def compute_bra(
    own_x: float,
    own_z: float,
    own_heading_deg: float,
    tgt_x: float,
    tgt_y: float,
    tgt_z: float,
) -> dict[str, float | int]:
    dx = tgt_x - own_x
    dz = tgt_z - own_z
    bearing = math.degrees(math.atan2(dz, dx)) % 360.0
    range_nm = math.hypot(dx, dz) / METERS_PER_NM
    alt_ft = max(0.0, tgt_y * FEET_PER_METER)
    rel = (bearing - own_heading_deg) % 360.0
    clock = int((rel + 15.0) // 30.0) % 12 or 12
    return {"bearing_deg": round(bearing, 1), "range_nm": round(range_nm, 1), "altitude_ft": round(alt_ft, 0), "clock": clock}
