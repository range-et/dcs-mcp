def check_live_state_grounding(user_text: str, answer_text: str, observed_live: bool) -> str:
    if observed_live is True:
        return ''
    low = user_text.strip().lower().replace('\u2019', "'")
    help_terms = ('keybind', 'binding', 'command', 'button', 'hotkey', 'shortcut', 'workflow', 'procedure', 'how do i', 'how to', 'startup', 'cold start', 'capacity', 'maximum', 'modeled')
    if any(k in low for k in help_terms):
        return ''
    is_q = low.endswith('?') or low.startswith(('what ', 'whats ', "what's ", 'how much ', 'how many ', 'are ', 'is ', 'check my '))
    state_nouns = ('fuel', 'altitude', 'airspeed', 'heading', 'rpm', 'aoa', 'missile', 'missiles', 'ammo', 'loadout', 'bingo', 'hydraulic')
    status_nouns = ('gear', 'flaps', 'hook', 'speedbrake', 'airbrake', 'lights', 'master arm', 'battery', 'canopy', 'radar')
    asks_live = is_q and (any(n in low for n in state_nouns) or (low.startswith(('are my ', 'is my ', 'check my ', 'is the ', 'are the ')) and any(n in low for n in status_nouns)))
    if not asks_live:
        return ''
    ans_low = answer_text.lower()
    honest = ('unavailable', 'not observed', 'no active', 'offline', 'not connected', 'cannot read', "can't read", 'unknown')
    if any(h in ans_low for h in honest) and not any(ch.isdigit() for ch in answer_text):
        return ''
    return 'Live simulator telemetry was not observed in this turn (no active cockpit reading). Connect to an active DCS flight or use /telemetry <topic> and /read <field_id>.'
