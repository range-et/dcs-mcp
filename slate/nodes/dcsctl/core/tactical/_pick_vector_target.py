def _pick_vector_target(snapshot: TacticalSnapshot, q: str, own_x: float, own_z: float) -> tuple[str, str, float, float, float] | None:
    ql = ' '.join(q.strip().split()).lower()
    st_hit = ql in ('st', 'surface target', 'target', 'ammo dump', 'objective')
    ip_hit = ql in ('ip', 'initial point')
    digits = ''.join(ch for ch in ql if ch.isdigit())
    for idx, wp in enumerate(snapshot.waypoints, 1):
        wn = wp.name.lower()
        if ql == wn or (ql and ql in wn) or (st_hit and bool(re.search(r'\b(?:st|target|dump)\b', wn))) or (ip_hit and bool(re.search(r'\bip\b', wn))) or (digits and any(p in ql for p in ('wp', 'sp', 'steerpoint', 'waypoint')) and (wn.endswith(digits) or str(idx) == digits)):
            return (wp.name, 'waypoint', wp.x, wp.y, wp.z)
    if (ql == 'bull' or 'bullseye' in ql) and snapshot.bullseye_x is not None and snapshot.bullseye_z is not None:
        return ('Bullseye', 'bullseye', snapshot.bullseye_x, 0.0, snapshot.bullseye_z)
    fabs = [ab for ab in snapshot.airbases if snapshot.own_coalition not in (1, 2) or ab.coalition == snapshot.own_coalition]
    named_ab = [ab for ab in fabs if ql and ql in ab.name.lower()]
    want_boat = any(k in ql for k in ('boat', 'carrier', 'mother', 'stennis', 'cvn'))
    boats = [ab for ab in fabs if any(k in ab.name.lower() for k in ('cvn', 'stennis', 'roosevelt', 'lincoln', 'washington', 'truman', 'forrestal', 'kuznecov', 'kuznetsov', 'tarawa', 'carrier'))] if want_boat else []
    ab_pool = named_ab or boats or (fabs if (want_boat or any(k in ql for k in ('home', 'base', 'divert', 'airfield', 'airport'))) else [])
    if named_ab:
        ab = min(named_ab, key=lambda a: (a.x - own_x) ** 2 + (a.z - own_z) ** 2)
        return (ab.name, 'airbase', ab.x, ab.y, ab.z)
    if re.search(r'\b(?:bandit|enemy|bogey|hostile|fighter|mig|su|threat)\b', ql):
        hostiles = [c for c in snapshot.contacts if snapshot.own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != snapshot.own_coalition]
        pool = [c for c in hostiles if not is_ground_threat(c)] or hostiles
        if pool:
            best = min(pool, key=lambda c: (c.x - own_x) ** 2 + (c.z - own_z) ** 2)
            return (f'{best.type_name} ({best.name})', 'bandit', best.x, best.y, best.z)
    if ab_pool:
        ab = min(ab_pool, key=lambda a: (a.x - own_x) ** 2 + (a.z - own_z) ** 2)
        return (ab.name, 'airbase', ab.x, ab.y, ab.z)
    return None
