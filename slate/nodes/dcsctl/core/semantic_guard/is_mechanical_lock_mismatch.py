def is_mechanical_lock_mismatch(user_text: str, control_label: str, aircraft: str = '') -> str:
    u = user_text.lower().strip()
    lbl = control_label.lower()
    u_bare = u.rstrip('.!? ')
    if re.search(r'\b(?:camera|view|glance)\b', lbl) and not re.search(r'\b(?:gun|trigger|sight)\b', lbl) and not re.search(r'\b(?:camera|view|views|glance|look|zoom|external|flyby|chase|f2|f9)\b', u):
        return 'camera_view_mismatch'
    if re.search(r'\b(?:electric(?:al)?\s+power|main\s+p(?:ow|w)r|master\s+power|battery(?:\s+switch)?|generator)\b', lbl) and not re.search(r'\b(?:power|pwr|electric(?:al)?|batt(?:ery)?|gen(?:erator)?|cold\s*start|start\s*up|startup|avionics|bus|apu)\b', u):
        return 'electrical_power_mismatch'
    break_lock = bool(re.search(r'\b(?:(?:break|drop|unlock|clear|cancel|release|undesignate|deselect)\s+(?:(?:the|my|our|that|this|current)\s+)?(?:radar\s+|target\s+)?lock|(?:unlock|undesignate|deselect)\s+(?:(?:the|my|our|that|this|current)\s+)?(?:radar|target|bandit|bogey|contact))\b', u)) or u_bare in ('unlock', 'undesignate')
    combat_lock = (not break_lock) and (bool(re.search(r'\b(?:lock\s+(?:on(?:\s*to)?\s+)?(?:the\s+|a\s+|an\s+)?(?:him|her|them|that|this|up|on|bandit|bogey|target|enemy|hostile|plane|jet|ground|tank|sam|convoy)|radar\s+lock|target\s+lock|shkval\s+lock|maverick\s+lock|acquire\s+(?:the\s+)?(?:target|lock|him|bandit))\b', u)) or u_bare in ('lock', 'lock up', 'lock him up', 'lock that guy', 'lock on'))
    reason = ''
    if combat_lock or break_lock:
        mech_words = ('throttle', 'propeller', 'mixture', 'canopy', 'tailwheel', 'tail wheel', 'locking lever', 'harness', 'gear', 'emergency', 'master arm', 'flap', 'pilot body')
        is_tdc = 'designator' in lbl or 'tdc' in lbl
        arm_ok = 'master arm' in lbl and bool(re.search(r'\b(?:go\s+hot|weapons?\s+hot|arm(?:ed)?)\b', u))
        fire_words = ('gun fire', 'weapon fire', 'fire gun', 'weapon release', 'fire cannon', 'trigger')
        caps = capabilities_for_aircraft(aircraft) if (aircraft in SUPPORTED or aircraft in ('UH-60L', 'MB-339A')) else None
        aa_phrase = bool(re.search(r'\b(?:bandit|bogey|him|that\s+guy|plane|jet|radar\s+lock)\b', u))
        ag_lock_ok = caps is not None and caps.has_ag_lock and not aa_phrase and bool(re.search(r'\b(?:target|shkval|maverick|ground|tank|sam|convoy|laser|elint)\b', u))
        if combat_lock and caps is not None and caps.aa_radar == 'none' and not ag_lock_ok:
            reason = 'non_radar_aircraft_lock_blocked'
        elif not is_tdc and not arm_ok and any(m in lbl for m in mech_words) and not any(m in u for m in mech_words):
            reason = 'mechanical_lock_mismatch'
        elif break_lock and (lbl == 'select' or 'tms up' in lbl or 'target management switch - up' in lbl or 'sensor control switch - right' in lbl or ('target lock' in lbl and 'unlock' not in lbl)):
            reason = 'break_lock_opposite_control'
        elif any(f in lbl for f in fire_words) and (break_lock or not re.search(r'\b(?:fire|shoot|pickle|release|fox|rifle|magnum|bruiser)\b', u)):
            reason = 'lock_weapon_fire_mismatch'
    return reason
