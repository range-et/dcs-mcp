def _pick_vector_target(snapshot: TacticalSnapshot, q: str, own_x: float, own_z: float) -> tuple[str, str, float, float, float] | None:
    ql = ' '.join(q.strip().split()).lower()
    st_hit = ql in ('st', 'surface target', 'target', 'ammo dump', 'objective')
    ip_hit = ql in ('ip', 'initial point')
    digits = ''.join(ch for ch in ql if ch.isdigit())
    wp_key = bool(digits and any(p in ql for p in ('wp', 'sp', 'steerpoint', 'waypoint')))
    wp_pfx = r'\b(?:wp|sp|waypoint|steerpoint)[\s_-]*'
    has_num_wps = any(re.search(wp_pfx + r'\d+(?!\d)', w.name.lower()) or (not re.match(r'^tp\d+$', w.name.lower()) and re.search(r'(?:^|\D)\d+$', w.name.lower())) for w in snapshot.waypoints)
    wp_hit = next((wp for wp in snapshot.waypoints if ql == wp.name.lower() or (wp_key and bool(re.search(wp_pfx + digits + r'(?!\d)', wp.name.lower()))) or (st_hit and bool(re.search(r'\b(?:st|target|dump)\b', wp.name.lower()))) or (ip_hit and bool(re.search(r'\bip\b', wp.name.lower())))), None)
    if wp_hit is None:
        wp_hit = next((wp for idx, wp in enumerate(snapshot.waypoints, 1) if (wp_key and not re.match(r'^tp\d+$', wp.name.lower()) and bool(re.search(rf'(?:^|\D){digits}$', wp.name.lower()))) or (ql and not wp_key and ql in wp.name.lower()) or (wp_key and not has_num_wps and str(idx) == digits)), None)
    if wp_hit is not None:
        return (wp_hit.name, 'waypoint', wp_hit.x, wp_hit.y, wp_hit.z)
    if (ql == 'bull' or 'bullseye' in ql) and snapshot.bullseye_x is not None and snapshot.bullseye_z is not None:
        return ('Bullseye', 'bullseye', snapshot.bullseye_x, 0.0, snapshot.bullseye_z)
    fabs = [ab for ab in snapshot.airbases if snapshot.own_coalition not in (1, 2) or ab.coalition == snapshot.own_coalition]
    named_ab = [ab for ab in fabs if ql and ql in ab.name.lower()]
    want_boat = any(k in ql for k in ('boat', 'carrier', 'mother', 'stennis', 'cvn'))
    boats = [ab for ab in fabs if any(k in ab.name.lower() for k in ('cvn', 'stennis', 'roosevelt', 'lincoln', 'washington', 'truman', 'forrestal', 'kuznecov', 'kuznetsov', 'tarawa', 'carrier'))] if want_boat else []
    ab_pool = named_ab or (boats if want_boat else (fabs if any(k in ql for k in ('home', 'base', 'divert', 'airfield', 'airport')) else []))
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
