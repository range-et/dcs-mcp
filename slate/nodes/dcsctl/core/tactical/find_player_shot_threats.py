def find_player_shot_threats(
    snapshot: TacticalSnapshot,
    own_x: float,
    own_z: float,
    own_heading_deg: float,
    window_s: float = 25.0,
) -> dict[str, object]:
    pname = snapshot.player_name.strip().lower()
    matched = []
    for ev in snapshot.events:
        if ev.event_id != 1:
            continue
        age = snapshot.model_time_s - ev.model_time_s
        if age < -1.0 or age > window_s:
            continue
        tgt = ev.target.strip().lower()
        init = ev.initiator.strip().lower()
        is_me = (bool(pname) and tgt == pname) or (not pname and 'player' in tgt)
        from_me = (bool(pname) and init == pname) or (not pname and 'player' in init)
        if is_me and not from_me:
            matched.append((max(0.0, age), ev))
    if not matched:
        return {
            'active': False,
            'count': 0,
            'latest_weapon': '',
            'shooter': '',
            'bearing_deg': None,
            'age_s': None,
        }
    matched.sort(key=lambda item: item[0])
    best_age, latest = matched[0]
    brg: float | None = None
    for c in snapshot.contacts:
        if c.name == latest.initiator:
            brg = float(compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z)['bearing_deg'])
            break
    return {
        'active': True,
        'count': len(matched),
        'latest_weapon': latest.weapon,
        'shooter': latest.initiator,
        'bearing_deg': brg,
        'age_s': round(best_age, 1),
    }
