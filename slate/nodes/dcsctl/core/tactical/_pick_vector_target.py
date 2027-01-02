def _pick_vector_target(snapshot: TacticalSnapshot, q: str, own_x: float, own_z: float) -> tuple[str, str, float, float, float] | None:
    ql = ' '.join(q.strip().split()).lower()
    st_hit = ql in ('st', 'surface target', 'target', 'ammo dump', 'objective')
    ip_hit = ql in ('ip', 'initial point')
    digits = ''.join(ch for ch in ql if ch.isdigit())
    wp_key = bool(digits and any(p in ql for p in ('wp', 'sp', 'steerpoint', 'waypoint')))
    wp_pfx = r'\b(?:wp|sp|waypoint|steerpoint)[\s_-]*'
    has_num_wps = any(
        re.search(wp_pfx + r'\d+(?!\d)', w.name.lower()) or
        (not re.match(r'^tp\d+$', w.name.lower()) and re.search(r'(?:^|\D)\d+$', w.name.lower()))
        for w in snapshot.waypoints
    )
    wp_hit = next(
        (
            wp
            for wp in snapshot.waypoints
            if ql == wp.name.lower()
            or (wp_key and bool(re.search(wp_pfx + digits + r'(?!\d)', wp.name.lower())))
            or (st_hit and bool(re.search(r'\b(?:st|target|dump)\b', wp.name.lower())))
            or (ip_hit and bool(re.search(r'\bip\b', wp.name.lower())))
        ),
        None
    ) or next(
        (
            wp
            for idx, wp in enumerate(snapshot.waypoints, 1)
            if (wp_key and not re.match(r'^tp\d+$', wp.name.lower()) and bool(re.search(rf'(?:^|\D){digits}$', wp.name.lower())))
            or (ql and not wp_key and ql in wp.name.lower())
            or (wp_key and not has_num_wps and str(idx) == digits)
        ),
        None
    )
    if wp_hit is not None:
        return (wp_hit.name, 'waypoint', wp_hit.x, wp_hit.y, wp_hit.z)
    if (ql == 'bull' or 'bullseye' in ql) and snapshot.bullseye_x is not None and snapshot.bullseye_z is not None:
        return ('Bullseye', 'bullseye', snapshot.bullseye_x, 0.0, snapshot.bullseye_z)
    fabs = [ab for ab in snapshot.airbases if snapshot.own_coalition not in (1, 2) or ab.coalition == snapshot.own_coalition]
    named_ab = [ab for ab in fabs if ql and ql in ab.name.lower()]
    want_boat = any(k in ql for k in ('boat', 'carrier', 'mother', 'mom', 'ship', 'stennis', 'cvn', 'truman', 'roosevelt', 'lincoln', 'washington', 'forrestal', 'tarawa', 'kuznetsov'))
    want_land = any(k in ql for k in ('airbase', 'airfield', 'airport', 'runway', 'divert'))
    want_home = any(k in ql for k in ('home', 'base', 'rtb'))
    _ship_kw = ('cvn', 'stennis', 'roosevelt', 'lincoln', 'washington', 'truman', 'forrestal', 'kuznecov', 'kuznetsov', 'tarawa', 'carrier')
    carriers = [ab for ab in fabs if ab.category == 'CARRIER']
    ships = carriers or [ab for ab in fabs if ab.category == 'SHIP' or (not ab.category and any(k in ab.name.lower() for k in _ship_kw))]
    lands = [ab for ab in fabs if ab.category in ('AIRDROME', 'HELIPAD') or (not ab.category and ab not in ships)]
    ab_pool = named_ab or (ships if want_boat else ((lands or fabs) if want_land else ((carriers or fabs) if want_home else [])))
    if named_ab:
        ab = min(named_ab, key=lambda a: (a.x - own_x) ** 2 + (a.z - own_z) ** 2)
        return (ab.name, 'airbase', ab.x, ab.y, ab.z)
    hostiles = [c for c in snapshot.contacts if snapshot.own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != snapshot.own_coalition]
    air_h = [c for c in hostiles if not is_ground_threat(c)] or hostiles
    named_h = [c for c in air_h if ql and (ql in c.type_name.lower() or ql in c.name.lower())] if not ab_pool else []
    want_bandit = bool(named_h) or bool(re.search(r'\b(?:bandit|bandits|enemy|bogey|hostile|fighter|mig|su|threat)\b', ql))
    if want_bandit and (named_h or air_h):
        best = min(named_h or air_h, key=lambda c: (c.x - own_x) ** 2 + (c.z - own_z) ** 2)
        return (f'{best.type_name} ({best.name})', 'bandit', best.x, best.y, best.z)
    if ab_pool:
        ab = min(ab_pool, key=lambda a: (a.x - own_x) ** 2 + (a.z - own_z) ** 2)
        return (ab.name, 'airbase', ab.x, ab.y, ab.z)
    return None
