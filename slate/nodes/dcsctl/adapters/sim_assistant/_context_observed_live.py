def _context_observed_live(system: str, text: str) -> bool:
    low = text.lower()
    words = set(re.findall(r'[a-z]+', low))
    live = '\n'.join(ln for ln in system.splitlines() if ln.startswith(('Flight state:', 'Flight phase:', 'Trend', 'Cockpit state/alerts:', 'Engine:', 'Stores:', 'Threat/RWR:', 'Tactical:')))
    live_l = live.lower()
    unobserved = {'hydraulic', 'battery', 'canopy', 'lights', 'light'}
    if (words & unobserved) or 'parking brake' in low:
        return False
    pairs = (('stores:', {'missile', 'missiles', 'ammo', 'gun', 'guns', 'loadout', 'stores', 'chaff', 'flare', 'flares', 'weapon', 'weapons'}),
             ('kt ias', {'airspeed', 'speed', 'ias'}),
             ('ft agl', {'altitude', 'agl'}),
             ('hdg ', {'heading', 'hdg'}),
             ('gear ', {'gear'}),
             ('speedbrake ', {'speedbrake', 'airbrake'}),
             ('fuel ', {'fuel', 'bingo'}),
             ('rpm ', {'rpm'}),
             ('aoa ', {'aoa'}),
             ('threat/rwr:', {'rwr', 'threat', 'spike', 'spiked'}),
             ('tactical:', {'bandit', 'bandits', 'bogey', 'picture'}),
             ('flaps ', {'flaps', 'flap'}),
             ('hook', {'hook'}),
             ('fcr ', {'fcr'}),
             ('hmd ', {'hmd'}),
             ('master arm ', {'arm'}),
             ('cockpit state/alerts:', {'beeping', 'beep', 'caution', 'warning'}))
    asked = [marker for marker, keys in pairs if words & keys]
    return bool(asked) and all(marker in live_l for marker in asked)
