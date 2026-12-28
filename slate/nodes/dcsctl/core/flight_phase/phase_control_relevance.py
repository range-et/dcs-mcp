def phase_control_relevance(
    phase: FlightPhase,
    label: str,
    user_text: str,
    *,
    under_threat: bool = False,
) -> int:
    if phase == 'offline':
        return 0
    ll = label.lower()
    ut = user_text.lower()
    airborne = phase in ('takeoff_climb', 'cruise_nav', 'bvr_combat', 'wvr_dogfight', 'aar_refuel', 'approach_landing')
    approach_rollout = phase == 'approach_landing' and any(t in ll for t in ('wheel brake', 'anti-skid', 'antiskid'))
    dual_airborne = any(t in ll for t in ('undesignate', 'autopilot', 'paddle', 'msl step', 'a/r disc', 'spoiler'))
    if airborne and not approach_rollout and not dual_airborne and any(t in ll for t in GROUND_ONLY_TERMS):
        return 0 if any(t in ut for t in ('wheel', 'park', 'nws', 'nose wheel', 'nosewheel', 'chock', 'salute', 'catapult', 'launch bar', 'wing fold', 'anti-skid', 'antiskid')) else -1
    if (phase in ('bvr_combat', 'wvr_dogfight') and any(t in ll for t in AIRBORNE_GEAR_TERMS)) or (phase == 'carrier_deck' and 'gear' in ll and 'up' in ll):
        return 0 if 'gear' in ut else -1
    if phase in ('cold_parking', 'taxi_ground', 'carrier_deck', 'takeoff_climb', 'approach_landing') and not under_threat and any(t in ll for t in COMBAT_SYSTEM_TERMS):
        explicit_c = any(w in ut for w in ('radar', 'fcr', 'tws', 'rws', 'bvr', 'chaff', 'flare', 'cms', 'countermeasure', 'jammer', 'ecm', 'master arm', 'weapon', 'amraam', 'sparrow', 'sidewinder', 'phoenix', 'aim', 'gun', 'missile', 'dogfight', 'dgft', 'acm', 'lock', 'pickle', 'fox', 'salute', 'test'))
        return 0 if explicit_c else -1
    return 1 if any(t in ll for t in PHASE_BOOST_TERMS.get(phase, ())) else 0
