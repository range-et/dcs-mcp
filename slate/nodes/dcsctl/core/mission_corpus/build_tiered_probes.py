def build_tiered_probes(spec: ScenarioSpec) -> tuple[PilotProbe, ...]:
    ac, sit = spec.aircraft, spec.situation
    low_vis = spec.time_of_day in ('night', 'dusk', 'dawn') or spec.weather in ('storm', 'fog')
    if sit == 'bvr_intercept':
        key = 'bvr_f14' if ac in F14 else ('bvr_click' if ac in CLICKABLE_AIRCRAFT else 'bvr_fc3')
        return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
    if sit == 'guns_dogfight':
        key = 'guns_f14' if ac in F14 else ('guns_f16' if ac in F16 else ('guns_warbird' if ac in WARBIRD_AIRCRAFT else ('guns_radar' if ac not in NON_RADAR_COMBAT else 'guns_other')))
        return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
    if sit == 'carrier_approach':
        key = 'carrier_approach'
        return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
    if sit == 'carrier_deck':
        key = 'carrier_deck_skijump' if ac in FC3 else 'carrier_deck'
        return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
    if sit == 'land_approach':
        key = 'land_warbird' if ac in WARBIRD_AIRCRAFT else ('land_low_vis' if low_vis else 'land_vfr')
        return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
    if sit == 'cold_start':
        key = 'cold_click' if ac in CLICKABLE_AIRCRAFT else 'cold_fc3'
        return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
    key = 'airborne_other' if spec.start_mode in ('airborne', 'approach') else 'ground_other'
    return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
