def format_awacs_call(
    mode: str,
    contacts: tuple[TacticalContact, ...],
    airbases: tuple[TacticalAirbase, ...],
    own_coalition: int,
    own_x: float,
    own_z: float,
    own_heading_deg: float,
    bullseye_x: float | None = None,
    bullseye_z: float | None = None,
    fuel_kg: float | None = None,
) -> str:
    m = mode.strip().lower().replace('-', '_')
    if m in ('divert', 'vector_home', 'home'):
        fabs = tuple(ab for ab in airbases if ab.coalition == own_coalition)
        if own_coalition not in (1, 2):
            fabs = airbases
        div = nearest_friendly_divert(fabs, own_x, own_z, own_heading_deg, fuel_kg)
        if div is None:
            return 'Overlord: no friendly airbases available.'
        fn = '' if div['has_enough_fuel'] is None else (', fuel good.' if div['has_enough_fuel'] else ', BINGO warning.')
        brg = round(float(str(div['bearing_deg']))) % 360
        rng = float(str(div['range_nm']))
        return f"Overlord: vector {div['airbase']}, bearing {brg:03d} for {rng:.1f} NM, turn {div['turn']}{fn or '.'}"
    if m == 'declare':
        if not contacts:
            return 'Overlord: clean, no radar contacts ahead.'
        ra = sorted(((compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c) for c in contacts), key=lambda p: (abs((float(p[0]['bearing_deg']) - own_heading_deg + 540.0) % 360.0 - 180.0), float(p[0]['range_nm'])))
        bra, c = ra[0]
        tag = 'FRIENDLY' if (own_coalition in (1, 2) and c.coalition == own_coalition) else ('HOSTILE' if (own_coalition in (1, 2) and c.coalition in (1, 2)) else 'NEUTRAL')
        return f"Overlord: {tag}, {c.type_name}, BRAA {round(float(bra['bearing_deg'])) % 360:03d}/{float(bra['range_nm']):.1f}, {int(bra['altitude_ft'])} ft."
    hostiles = [c for c in contacts if own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != own_coalition]
    if not hostiles:
        return 'Overlord: picture clean.'
    air = [c for c in hostiles if not is_ground_threat(c)]
    sam = [c for c in hostiles if is_ground_threat(c)]
    primary = air or sam
    g_tag = '' if air else ' (SAM/ground)'
    ranked = sorted(((compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c) for c in primary), key=lambda p: float(p[0]['range_nm']))
    bra0, c0 = ranked[0]
    asp0 = compute_aspect(own_x, own_z, c0.x, c0.z, c0.vx, c0.vz)
    if m == 'bullseye' and bullseye_x is not None and bullseye_z is not None:
        bull = compute_bra(bullseye_x, bullseye_z, 0.0, c0.x, c0.y, c0.z)
        out = f"Overlord: Bullseye {round(float(bull['bearing_deg'])) % 360:03d}/{float(bull['range_nm']):.1f}, Angels {round(float(bra0['altitude_ft']) / 1000.0)}, {asp0['aspect']}, {asp0['speed_kt']} kt, {c0.type_name}{g_tag}."
    elif m == 'bullseye':
        out = 'Overlord: bullseye reference point unavailable in current mission.'
    elif m == 'bogey_dope':
        out = f"Overlord: BRAA {round(float(bra0['bearing_deg'])) % 360:03d}/{float(bra0['range_nm']):.1f}, {int(bra0['altitude_ft'])} ft, {asp0['aspect']}, {asp0['speed_kt']} kt, {c0.type_name}{g_tag}."
    elif air:
        parts = [f"{GROUP_CALLSIGNS[i]} ({c.type_name}): BRAA {round(float(bra['bearing_deg'])) % 360:03d}/{float(bra['range_nm']):.1f}, Angels {round(float(bra['altitude_ft']) / 1000.0)}, {compute_aspect(own_x, own_z, c.x, c.z, c.vx, c.vz)['aspect']}." for i, (bra, c) in enumerate(ranked[: len(GROUP_CALLSIGNS)])]
        sam_ranked = sorted(((compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c) for c in sam), key=lambda p: float(p[0]['range_nm'])) if sam else []
        sam_txt = (' SAM/Ground (AVOID): ' + '; '.join(f"{c.type_name} {round(float(bra['bearing_deg'])) % 360:03d}/{float(bra['range_nm']):.1f}" for bra, c in sam_ranked[:3]) + '.') if sam_ranked else ''
        out = 'Overlord picture: ' + ' '.join(parts) + sam_txt
    else:
        out = 'Overlord picture: no airborne bandits. SAM/Ground (AVOID): ' + '; '.join(f"{c.type_name} {round(float(bra['bearing_deg'])) % 360:03d}/{float(bra['range_nm']):.1f}" for bra, c in ranked[:3]) + '.'
    return out
