def format_awacs_call(  # noqa: PLR0911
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
        div = nearest_friendly_divert(airbases, own_x, own_z, own_heading_deg, fuel_kg)
        if div is None:
            return 'Overlord: no friendly airbases available.'
        fuel_note = '' if div['has_enough_fuel'] is None else (', fuel good.' if div['has_enough_fuel'] else ', BINGO warning.')
        brg = round(float(str(div['bearing_deg'])))
        rng = float(str(div['range_nm']))
        return f"Overlord: vector {div['airbase']}, bearing {brg:03d} for {rng:.1f} NM, turn {div['turn']}{fuel_note or '.'}"
    if m == 'declare':
        if not contacts:
            return 'Overlord: clean, no radar contacts ahead.'
        ranked_all = sorted(
            ((compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c) for c in contacts),
            key=lambda pair: (abs((float(pair[0]['bearing_deg']) - own_heading_deg + 540.0) % 360.0 - 180.0), float(pair[0]['range_nm']))
        )
        bra, c = ranked_all[0]
        tag = (
            'FRIENDLY' if (own_coalition in (1, 2) and c.coalition == own_coalition)
            else ('HOSTILE' if (own_coalition in (1, 2) and c.coalition in (1, 2))
            else 'NEUTRAL')
        )
        return f"Overlord: {tag}, {c.type_name}, BRAA {round(float(bra['bearing_deg'])):03d}/{float(bra['range_nm']):.1f}, {int(bra['altitude_ft'])} ft."
    hostiles = [c for c in contacts if own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != own_coalition]
    if not hostiles:
        return 'Overlord: picture clean.'
    ranked = sorted(
        ((compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c) for c in hostiles),
        key=lambda pair: float(pair[0]['range_nm'])
    )
    bra0, c0 = ranked[0]
    asp0 = compute_aspect(own_x, own_z, c0.x, c0.z, c0.vx, c0.vz)
    if m == 'bullseye':
        if bullseye_x is None or bullseye_z is None:
            return 'Overlord: bullseye reference point unavailable in current mission.'
        bull = compute_bra(bullseye_x, bullseye_z, 0.0, c0.x, c0.y, c0.z)
        return f"Overlord: Bullseye {round(float(bull['bearing_deg'])):03d}/{float(bull['range_nm']):.1f}, Angels {round(float(bra0['altitude_ft']) / 1000.0)}, {asp0['aspect']}, {asp0['speed_kt']} kt, {c0.type_name}."
    if m == 'bogey_dope':
        return f"Overlord: BRAA {round(float(bra0['bearing_deg'])):03d}/{float(bra0['range_nm']):.1f}, {int(bra0['altitude_ft'])} ft, {asp0['aspect']}, {asp0['speed_kt']} kt, {c0.type_name}."
    parts = [
        f"{GROUP_CALLSIGNS[idx]} ({c.type_name}): BRAA {round(float(bra['bearing_deg'])):03d}/{float(bra['range_nm']):.1f}, Angels {round(float(bra['altitude_ft']) / 1000.0)}, {compute_aspect(own_x, own_z, c.x, c.z, c.vx, c.vz)['aspect']}."
        for idx, (bra, c) in enumerate(ranked[: len(GROUP_CALLSIGNS)])
    ]
    return 'Overlord picture: ' + ' '.join(parts)
