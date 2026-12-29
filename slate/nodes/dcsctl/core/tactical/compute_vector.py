def compute_vector(
    snapshot: TacticalSnapshot,
    target: str,
    own_x: float,
    own_z: float,
    own_heading_deg: float,
    own_alt_ft: float | None = None,
    ias_kt: float | None = None,
) -> dict[str, object]:
    q = ' '.join(target.strip().lower().split()) or 'bandit'
    picked = _pick_vector_target(snapshot, q, own_x, own_z)
    if picked is None:
        return {'found': False, 'target': target, 'summary': f'No matching vector target for {target!r} in current mission.'}
    lbl, kind, tx, ty, tz = picked
    bra = compute_bra(own_x, own_z, own_heading_deg, tx, ty, tz)
    brg = round(float(bra['bearing_deg'])) % 360
    rng = float(bra['range_nm'])
    delta = round((float(bra['bearing_deg']) - own_heading_deg + 540.0) % 360.0 - 180.0)
    tdir = 'on nose' if abs(delta) < 8 else ('right' if delta > 0 else 'left')
    alt_ft = int(bra['altitude_ft']) if ty > 1.0 else None
    alt_d = (alt_ft - round(own_alt_ft)) if (alt_ft is not None and own_alt_ft is not None) else None
    eta = round((rng / ias_kt) * 60.0, 1) if (ias_kt is not None and ias_kt >= 40.0 and rng > 0.2) else None
    aspect: str | None = None
    speed_kt: int | None = None
    if kind == 'bandit':
        hit_c = next((c for c in snapshot.contacts if f'{c.type_name} ({c.name})' == lbl), None)
        if hit_c is not None:
            asp = compute_aspect(own_x, own_z, hit_c.x, hit_c.z, hit_c.vx, hit_c.vz)
            aspect = str(asp['aspect'])
            speed_kt = int(str(asp['speed_kt']))
    turn_txt = 'dead ahead' if tdir == 'on nose' else f'turn {tdir} {abs(delta)} deg'
    extra = f', {alt_ft} ft' if alt_ft is not None else ''
    asp_lbl = 'DRAGGING (cold)' if aspect == 'DRAGGING' else (aspect or '')
    asp_txt = f', {asp_lbl} {speed_kt} kt' if (asp_lbl and speed_kt is not None) else ''
    eta_txt = f', ETA {eta:.1f} min' if eta is not None else ''
    summary = f'{lbl}: heading {brg:03d} ({turn_txt}), {rng:.1f} NM{extra}{asp_txt}{eta_txt}.'
    return {
        'found': True,
        'label': lbl,
        'kind': kind,
        'bearing_deg': brg,
        'range_nm': rng,
        'turn_deg': delta,
        'turn_dir': tdir,
        'clock': int(bra['clock']),
        'altitude_ft': alt_ft,
        'alt_delta_ft': alt_d,
        'aspect': aspect,
        'speed_kt': speed_kt,
        'eta_min': eta,
        'summary': summary,
    }
