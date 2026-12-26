def normalize_power_mode(text: str) -> PowerMode | None:
    low = ' '.join(text.lower().replace('-', ' ').replace('_', ' ').split())
    if not low:
        return None
    rules: tuple[tuple[tuple[str, ...], PowerMode], ...] = (
        ((('radiators auto', 'radiator auto', 'auto radiators', 'auto radiator', 'coolant auto'), 'radiators_auto')),
        ((('radiators open', 'radiator open', 'open radiators', 'open radiator', 'full cooling'), 'radiators_open')),
        ((('max continuous', 'maximum continuous', 'max cont', 'continuous power'), 'max_continuous')),
        ((('combat power', 'combat', 'wep', 'war emergency', 'full burner', 'max burner', 'buster', 'gate'), 'combat')),
        ((('takeoff power', 'takeoff', 'mil power', 'military power'), 'takeoff')),
        ((('climb power', 'climb'), 'climb')),
        ((('cruise power', 'cruise', 'endurance', 'economy'), 'cruise')),
        ((('approach power', 'approach', 'on speed', 'apc', 'auto throttle'), 'approach')),
        ((('flight idle', 'idle power', 'idle'), 'idle')),
    )
    for needles, mode in rules:
        if any(n in low for n in needles):
            return mode
    return None
