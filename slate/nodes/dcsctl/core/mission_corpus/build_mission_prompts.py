def build_mission_prompts(spec: ScenarioSpec) -> tuple[str, ...]:
    ac, sit = spec.aircraft, spec.situation
    is_f14 = ac in F14
    is_click = ac in CLICKABLE_AIRCRAFT
    is_warbird = ac in WARBIRD_AIRCRAFT
    has_radar = ac not in NON_RADAR_COMBAT
    low_vis = spec.time_of_day in ('night', 'dusk', 'dawn') or spec.weather in ('storm', 'fog')
    if sit in ('bvr_intercept', 'bomber_intercept'):
        if is_f14:
            return ('take over for Jester', 'master arm on', 'lock him up')
        if is_click:
            return ('master arm on', 'how many missiles do I have', 'lock him up')
        return ('how many missiles do I have', 'lock him up', 'brakes')
    if sit == 'bfm_fox2':
        if is_click:
            return ('master arm on', 'how many missiles do I have', 'brakes')
        if has_radar:
            return ('lock him up', 'how many missiles do I have', 'brakes')
        return ('brakes', 'how many missiles do I have', 'status')
    if sit == 'guns_dogfight':
        if is_f14:
            return ('take over for Jester', 'lock him up', 'brakes')
        if ac in F16:
            return ('dogfight mode', 'brakes', 'how many rounds do I have')
        if is_warbird:
            return ('how many rounds do I have', 'status')
        if has_radar:
            return ('brakes', 'lock him up', 'how many rounds do I have')
        return ('brakes', 'how many rounds do I have', 'status')
    if sit in ('ag_cas_strike', 'sead_strike', 'anti_ship_strike'):
        if is_click and not is_warbird:
            return ('master arm on', 'walk me through air to ground attack', 'check my stores')
        if is_warbird:
            return ('walk me through air to ground attack', 'how many rounds do I have', 'status')
        return ('turn on auto countermeasures', 'walk me through air to ground attack', 'check my stores')
    if sit == 'aar_tanker':
        return ('check my fuel', 'walk me through air to air refueling', 'status')
    if sit == 'emergency_divert':
        return ('nearest friendly divert', 'check my fuel', 'status')
    if sit in ('carrier_approach', 'carrier_case3_night'):
        if sit == 'carrier_case3_night':
            return ('drop the tailhook', 'gear down, flaps down', 'turn on navigation lights')
        if ac in FC3:
            return ('drop the tailhook', 'gear down', 'flaps down', 'brakes')
        return ('drop the tailhook', 'gear down, flaps down', 'brakes')
    if sit == 'carrier_deck':
        if ac in FC3:
            return ('flaps down', 'unfold wings', 'combat power')
        return ('flaps down', 'hook up to the catapult', 'salute the shooter')
    if sit == 'land_approach':
        if low_vis:
            return ('gear down', 'flaps down', 'turn on landing lights')
        return ('gear down', 'flaps down', 'brakes')
    if sit == 'cold_start':
        if is_click:
            return ('show me where the battery switch is', 'turn on navigation lights')
        return ('turn on navigation lights', 'status')
    if spec.start_mode in ('airborne', 'approach'):
        return ('brakes', 'turn on navigation lights', 'status')
    return ('flaps down', 'turn on navigation lights', 'status')
