def build_mission_prompts(spec: ScenarioSpec) -> tuple[str, ...]:
    ac, sit = spec.aircraft, spec.situation
    is_f14 = ac in F14
    is_click = ac in CLICKABLE_AIRCRAFT
    is_warbird = ac in WARBIRD_AIRCRAFT
    has_radar = ac not in NON_RADAR_COMBAT
    low_vis = spec.time_of_day in ('night', 'dusk', 'dawn') or spec.weather in ('storm', 'fog')
    res: tuple[str, ...]
    if sit in ('bvr_intercept', 'bomber_intercept'):
        res = ('take over for Jester', 'master arm on', 'lock him up') if is_f14 else (('master arm on', 'how many missiles do I have', 'lock him up') if is_click else ('how many missiles do I have', 'lock him up', 'brakes'))
    elif sit == 'bfm_fox2':
        res = ('master arm on', 'how many missiles do I have', 'brakes') if is_click else (('lock him up', 'how many missiles do I have', 'brakes') if has_radar else ('brakes', 'how many missiles do I have', 'status'))
    elif sit == 'guns_dogfight':
        res = ('take over for Jester', 'lock him up', 'brakes') if is_f14 else (('dogfight mode', 'brakes', 'how many rounds do I have') if ac in F16 else (('how many rounds do I have', 'status') if is_warbird else (('brakes', 'lock him up', 'how many rounds do I have') if has_radar else ('brakes', 'how many rounds do I have', 'status'))))
    elif sit == 'tgp_lgb_strike':
        res = ('lantirn power on', 'walk me through lantirn strike', 'check my stores') if is_f14 else (('laser arm on', 'walk me through targeting pod strike', 'check my stores') if is_click else (('laser designator on', 'walk me through air to ground attack', 'check my stores') if ac == 'Su-25' else ('shkval on', 'walk me through shkval strike', 'check my stores')))
    elif sit in ('ag_cas_strike', 'sead_strike', 'anti_ship_strike'):
        res = ('master arm on', 'walk me through air to ground attack', 'check my stores') if (is_click and not is_warbird) else (('walk me through air to ground attack', 'how many rounds do I have', 'status') if is_warbird else ('turn on auto countermeasures', 'walk me through air to ground attack', 'check my stores'))
    elif sit == 'aar_tanker':
        res = ('check my fuel', 'walk me through air to air refueling', 'status')
    elif sit == 'emergency_divert':
        res = ('nearest friendly divert', 'check my fuel', 'status')
    elif sit in ('carrier_approach', 'carrier_case3_night'):
        res = ('drop the tailhook', 'gear down, flaps down', 'turn on navigation lights') if sit == 'carrier_case3_night' else (('drop the tailhook', 'gear down', 'flaps down', 'brakes') if ac in FC3 else ('drop the tailhook', 'gear down, flaps down', 'brakes'))
    elif sit == 'carrier_deck':
        res = ('flaps down', 'unfold wings', 'combat power') if ac in FC3 else ('flaps down', 'hook up to the catapult', 'salute the shooter')
    elif sit == 'land_approach':
        res = ('gear down', 'flaps down', 'turn on landing lights') if low_vis else ('gear down', 'flaps down', 'brakes')
    elif sit == 'cold_start':
        res = ('show me where the battery switch is', 'turn on navigation lights') if is_click else ('turn on navigation lights', 'status')
    else:
        res = ('brakes', 'turn on navigation lights', 'status') if spec.start_mode in ('airborne', 'approach') else ('flaps down', 'turn on navigation lights', 'status')
    return res
