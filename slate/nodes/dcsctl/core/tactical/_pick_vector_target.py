def _pick_vector_target(
    snapshot: TacticalSnapshot,
    q: str,
    own_x: float,
    own_z: float,
) -> tuple[str, str, float, float, float] | None:
    st_hit = q in ('st', 'surface target', 'target', 'ammo dump', 'objective')
    ip_hit = q in ('ip', 'initial point')
    digits = ''.join(ch for ch in q if ch.isdigit())
    for idx, wp in enumerate(snapshot.waypoints, 1):
        wn = wp.name.lower()
        if q == wn or (q and q in wn) or (st_hit and any(k in wn for k in ('st', 'target', 'dump'))) or (ip_hit and 'ip' in wn) or (digits and any(p in q for p in ('wp', 'sp', 'steerpoint', 'waypoint')) and (wn.endswith(digits) or str(idx) == digits)):
            return (wp.name, 'waypoint', wp.x, wp.y, wp.z)
    if (q == 'bull' or 'bullseye' in q) and snapshot.bullseye_x is not None and snapshot.bullseye_z is not None:
        return ('Bullseye', 'bullseye', snapshot.bullseye_x, 0.0, snapshot.bullseye_z)
    if any(k in q for k in ('bandit', 'enemy', 'bogey', 'hostile', 'fighter', 'mig', 'su', 'threat')):
        hostiles = [c for c in snapshot.contacts if snapshot.own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != snapshot.own_coalition]
        pool = [c for c in hostiles if not is_ground_threat(c)] or hostiles
        if pool:
            best = min(pool, key=lambda c: (c.x - own_x) ** 2 + (c.z - own_z) ** 2)
            return (f'{best.type_name} ({best.name})', 'bandit', best.x, best.y, best.z)
    fabs = [ab for ab in snapshot.airbases if snapshot.own_coalition not in (1, 2) or ab.coalition == snapshot.own_coalition]
    generic_ab = any(k in q for k in ('home', 'base', 'divert', 'boat', 'carrier', 'mother', 'airfield', 'airport'))
    ab_pool = fabs if generic_ab else [ab for ab in fabs if q and q in ab.name.lower()]
    if ab_pool:
        ab = min(ab_pool, key=lambda a: (a.x - own_x) ** 2 + (a.z - own_z) ** 2)
        return (ab.name, 'airbase', ab.x, ab.y, ab.z)
    return None
