def _context_observed_live(system: str, text: str) -> bool:
    low = text.lower()
    words = set(re.findall(r'[a-z]+', low))
    live = '\n'.join(ln for ln in system.splitlines() if ln.startswith(('Flight state:', 'Flight phase:', 'Trend', 'Cockpit state/alerts:', 'Engine:', 'Stores:', 'Threat/RWR:', 'Tactical:')))
    has_cockpit = 'Cockpit state/alerts:' in live
    unobserved = {'hydraulic', 'battery', 'canopy', 'lights', 'light'}
    cockpit_only = {'flaps', 'flap', 'hook', 'fcr'}
    if (words & unobserved) or 'parking brake' in low or ((bool(words & cockpit_only) or 'master arm' in low) and not has_cockpit):
        return False
    pairs = (('Stores:', {'missile', 'missiles', 'ammo', 'gun', 'guns', 'loadout', 'stores', 'chaff', 'flare', 'flares', 'weapon', 'weapons'}),
             ('kt IAS', {'airspeed', 'speed', 'ias'}),
             ('ft AGL', {'altitude', 'agl'}),
             ('HDG ', {'heading', 'hdg'}),
             ('gear ', {'gear'}),
             ('speedbrake ', {'speedbrake', 'airbrake'}),
             ('fuel ', {'fuel', 'bingo'}),
             ('RPM ', {'rpm'}),
             ('AoA ', {'aoa'}),
             ('Threat/RWR:', {'rwr', 'threat', 'spike', 'spiked'}),
             ('Tactical:', {'bandit', 'bandits', 'bogey', 'picture'}),
             ('Cockpit state/alerts:', {'beeping', 'beep', 'caution', 'warning', 'hmd', 'arm', 'flaps', 'flap', 'hook', 'fcr'}))
    asked = [marker for marker, keys in pairs if words & keys]
    return bool(asked) and all(marker in live for marker in asked)
