def normalize_power_mode(text: str) -> PowerMode | None:
    low = ' '.join(re.sub(r'[^a-z0-9\s]+', ' ', text.lower()).split())
    non_power = {'flap', 'flaps', 'trim', 'light', 'lights', 'checklist', 'clearance', 'cleared', 'mission', 'radar', 'mode', 'cutoff', 'cut', 'off', 'eject', 'wing', 'wings', 'sweep', 'swept', 'landing', 'gear', 'brake', 'brakes', 'lock', 'spawn', 'target', 'weapon', 'weapons', 'missile', 'missiles', 'gun', 'guns', 'switch', 'button', 'patrol', 'final', 'speed', 'next', 'cross'}
    if not low or bool(set(low.split()) & non_power):
        return None
    rules: tuple[tuple[tuple[str, ...], PowerMode], ...] = (
        (('radiators auto', 'radiator auto', 'auto radiators', 'auto radiator', 'coolant auto'), 'radiators_auto'),
        (('radiators open', 'radiator open', 'open radiators', 'open radiator', 'full cooling'), 'radiators_open'),
        (('max continuous', 'maximum continuous', 'max cont', 'continuous power'), 'max_continuous'),
        (('combat power', 'combat', 'wep', 'war emergency', 'full burner', 'max burner', 'buster', 'gate'), 'combat'),
        (('takeoff power', 'takeoff', 'mil power', 'military power'), 'takeoff'),
        (('climb power', 'climb'), 'climb'),
        (('cruise power', 'cruise', 'endurance', 'economy'), 'cruise'),
        (('approach power', 'approach', 'on speed', 'apc', 'auto throttle'), 'approach'),
        (('flight idle', 'idle power', 'idle'), 'idle')
    )
    for needles, mode in rules:
        if any(re.search(rf'\b{re.escape(n)}\b', low) for n in needles):
            return mode
    return None
