def _context_observed_live(system: str, text: str) -> bool:
    low = text.lower()
    words = set(re.findall(r'[a-z]+', low))
    unobserved = {'fuel', 'rpm', 'aoa', 'bingo', 'hydraulic', 'battery', 'canopy', 'flaps', 'flap', 'hook', 'lights', 'light'}
    if (words & unobserved) or 'parking brake' in low or 'master arm' in low:
        return False
    pairs = (
        ('Stores:', {'missile', 'missiles', 'ammo', 'gun', 'guns', 'loadout', 'stores', 'chaff', 'flare', 'flares', 'weapon', 'weapons'}),
        ('kt IAS', {'airspeed', 'speed', 'ias'}),
        ('ft AGL', {'altitude', 'agl'}),
        ('HDG ', {'heading', 'hdg'}),
        ('gear ', {'gear'}),
        ('speedbrake ', {'speedbrake', 'airbrake'}),
        ('Threat/RWR:', {'rwr', 'threat', 'spike', 'spiked'}),
        ('Tactical:', {'bandit', 'bandits', 'bogey', 'picture'})
    )
    return any(marker in system and bool(words & keys) for marker, keys in pairs)
