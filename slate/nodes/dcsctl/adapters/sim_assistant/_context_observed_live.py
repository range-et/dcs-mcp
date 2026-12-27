def _context_observed_live(system: str, text: str) -> bool:
    low = text.lower()
    words = set(re.findall(r'[a-z]+', low))
    unobserved = {'hydraulic', 'battery', 'canopy', 'flaps', 'flap', 'hook', 'lights', 'light'}
    if (words & unobserved) or 'parking brake' in low or 'master arm' in low:
        return False
    pairs = (
        ('Stores:', {'missile', 'missiles', 'ammo', 'gun', 'guns', 'loadout', 'stores', 'chaff', 'flare', 'flares', 'weapon', 'weapons'}),
        ('kt IAS', {'airspeed', 'speed', 'ias'}),
        ('ft AGL', {'altitude', 'agl'}),
        ('HDG ', {'heading', 'hdg'}),
        ('gear ', {'gear'}),
        ('speedbrake ', {'speedbrake', 'airbrake'}),
        ('fuel ', {'fuel', 'bingo'}),
        ('RPM ', {'rpm'}),
        ('AoA ', {'aoa'}),
        ('Threat/RWR:', {'rwr', 'threat', 'spike', 'spiked'}),
        ('Tactical:', {'bandit', 'bandits', 'bogey', 'picture'})
    )
    asked = [marker for marker, keys in pairs if words & keys]
    live = '\n'.join(ln for ln in system.splitlines() if ln.startswith(('Flight state:', 'Engine:', 'Stores:', 'Threat/RWR:', 'Tactical:')))
    return bool(asked) and all(marker in live for marker in asked)
