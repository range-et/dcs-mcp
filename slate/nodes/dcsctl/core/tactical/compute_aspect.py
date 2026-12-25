def compute_aspect(
    own_x: float,
    own_z: float,
    tgt_x: float,
    tgt_z: float,
    tgt_vx: float,
    tgt_vz: float,
) -> dict[str, object]:
    speed_mps = math.hypot(tgt_vx, tgt_vz)
    speed_kt = round(speed_mps * 1.943844)
    if speed_mps < 5.0:
        return {'aspect': 'STATIONARY', 'speed_kt': speed_kt, 'track_deg': 0}
    dx = own_x - tgt_x
    dz = own_z - tgt_z
    dist = math.hypot(dx, dz)
    track_deg = round(math.degrees(math.atan2(tgt_vz, tgt_vx)) % 360.0)
    if dist < 1.0:
        return {'aspect': 'HOT', 'speed_kt': speed_kt, 'track_deg': track_deg}
    bearing_to_own = math.degrees(math.atan2(dz, dx)) % 360.0
    rel = (track_deg - bearing_to_own + 540.0) % 360.0 - 180.0
    abs_rel = abs(rel)
    side = 'RIGHT' if rel > 0 else 'LEFT'
    if abs_rel <= 30.0:
        aspect = 'HOT'
    elif abs_rel <= 70.0:
        aspect = f'FLANKING {side}'
    elif abs_rel <= 110.0:
        aspect = f'BEAMING {side}'
    else:
        aspect = 'DRAGGING'
    return {'aspect': aspect, 'speed_kt': speed_kt, 'track_deg': track_deg}
