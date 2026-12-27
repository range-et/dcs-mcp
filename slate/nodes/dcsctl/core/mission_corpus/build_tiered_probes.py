def build_tiered_probes(spec: ScenarioSpec) -> tuple[PilotProbe, ...]:
    ac, sit = spec.aircraft, spec.situation
    low_vis = spec.time_of_day in ('night', 'dusk', 'dawn') or spec.weather in ('storm', 'fog')
    is_click = ac in CLICKABLE_AIRCRAFT
    is_warbird = ac in WARBIRD_AIRCRAFT
    if sit in ('bvr_intercept', 'bomber_intercept'):
        key = 'bvr_f14' if ac in F14 else ('bvr_click' if is_click else 'bvr_fc3')
    elif sit == 'bfm_fox2':
        key = 'bfm_fox2_click' if is_click else ('bfm_fox2_fc3' if ac not in NON_RADAR_COMBAT else 'bfm_fox2_attack')
    elif sit == 'guns_dogfight':
        key = 'guns_f14' if ac in F14 else ('guns_f16' if ac in F16 else ('guns_warbird' if is_warbird else ('guns_radar' if ac not in NON_RADAR_COMBAT else 'guns_other')))
    elif sit == 'tgp_lgb_strike':
        key = 'tgp_lgb_f14' if ac in F14 else ('tgp_lgb_click' if is_click else ('tgp_lgb_su25' if ac == 'Su-25' else 'tgp_lgb_fc3'))
    elif sit == 'ag_cas_strike':
        key = 'ag_cas_warbird' if is_warbird else ('ag_cas_click' if is_click else 'ag_cas_fc3')
    elif sit == 'sead_strike':
        key = 'sead_click' if is_click else 'sead_fc3'
    elif sit == 'anti_ship_strike':
        key = 'anti_ship_click' if is_click else 'anti_ship_fc3'
    elif sit == 'aar_tanker':
        key = 'aar_tanker'
    elif sit == 'emergency_divert':
        key = 'emergency_divert'
    elif sit == 'carrier_case3_night':
        key = 'carrier_case3_night'
    elif sit == 'carrier_approach':
        key = 'carrier_approach'
    elif sit == 'carrier_deck':
        key = 'carrier_deck_skijump' if ac in FC3 else 'carrier_deck'
    elif sit == 'land_approach':
        key = 'land_warbird' if is_warbird else ('land_low_vis' if low_vis else 'land_vfr')
    elif sit == 'cold_start':
        key = 'cold_click' if is_click else 'cold_fc3'
    else:
        key = 'airborne_other' if spec.start_mode in ('airborne', 'approach') else 'ground_other'
    return tuple(PilotProbe(tier=t, spoken_text=s, expected_intent=e) for t, s, e in PROBE_CATALOG[key])
