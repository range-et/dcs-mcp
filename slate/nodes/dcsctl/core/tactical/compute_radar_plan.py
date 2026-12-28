def compute_radar_plan(snapshot: TacticalSnapshot, own_x: float, own_z: float, own_heading_deg: float, own_alt_ft: float, target_index: int = 0) -> dict[str, object]:
    hostiles = [c for c in snapshot.contacts if snapshot.own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != snapshot.own_coalition and not is_ground_threat(c)]
    if not hostiles:
        return {'count': 0, 'target_index': 0, 'targets': [], 'active': None, 'recommended_mode': 'RWS', 'recommended_range_nm': 40, 'elev_deg': 0.0, 'elev_pulses': 0, 'need_turn': '', 'summary': 'No airborne hostiles detected for radar acquisition.'}
    ranked: list[dict[str, object]] = []
    for c in hostiles:
        bra = compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z)
        rng = float(bra['range_nm'])
        brg = round(float(bra['bearing_deg'])) % 360
        rel = round((float(bra['bearing_deg']) - own_heading_deg + 540.0) % 360.0 - 180.0)
        alt_ft = int(bra['altitude_ft'])
        alt_d = alt_ft - round(own_alt_ft)
        elev = round(max(-60.0, min(60.0, math.degrees(math.atan2(alt_d * 0.3048, max(500.0, rng * 1852.0))))), 1)
        ranked.append({'name': c.name, 'type_name': c.type_name, 'range_nm': rng, 'bearing_deg': brg, 'rel_deg': rel, 'clock': int(bra['clock']), 'alt_ft': alt_ft, 'alt_delta_ft': alt_d, 'elev_deg': elev})
    ranked.sort(key=lambda t: (float(str(t['range_nm'])), abs(int(str(t['rel_deg'])))))
    idx = target_index % len(ranked) if ranked else 0
    active = ranked[idx] if ranked else {}
    rng_a = float(str(active['range_nm'])) if active else 0.0
    rel_a = int(str(active['rel_deg'])) if active else 0
    elev_a = float(str(active['elev_deg'])) if active else 0.0
    mode = 'ACM' if rng_a <= 10.0 else ('TWS' if len(ranked) >= 2 else 'RWS')
    scale = next((s for s in (10, 20, 40, 80, 160) if s >= rng_a * 1.25), 160)
    pulses = max(-4, min(4, round(elev_a / 4.0)))
    turn_dir = 'right' if rel_a > 0 else 'left'
    need_turn = f'Outside radar gimbal ({abs(rel_a)} deg {turn_dir}): turn {turn_dir} to heading {int(str(active["bearing_deg"])):03d}.' if active and abs(rel_a) > 55 else ''
    summary = f'Bandit #{idx + 1}/{len(ranked)} {active["type_name"]}: {active["clock"]} o\'clock, {rng_a:.1f} NM, {active["alt_ft"]} ft (elev {elev_a:+.1f} deg) -> {mode} {scale} NM.' if active else 'No airborne hostiles detected for radar acquisition.'
    return {'count': len(ranked), 'target_index': idx, 'targets': ranked[:6], 'active': active, 'recommended_mode': mode, 'recommended_range_nm': scale, 'elev_deg': elev_a, 'elev_pulses': pulses, 'need_turn': need_turn, 'summary': summary}
