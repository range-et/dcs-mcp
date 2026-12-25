def check_live_state_grounding(user_text: str, answer_text: str, observed_live: bool) -> str:
    if observed_live:
        return ''
    low = user_text.strip().lower()
    help_terms = ('keybind', 'binding', 'command', 'button', 'hotkey', 'shortcut', 'workflow', 'procedure', 'how do i', 'how to', 'startup', 'cold start', 'modeled', 'modelled', 'supported', 'installed', 'exist', 'clickable', 'simulated')
    live_now = ('how much', 'how many', 'remaining', 'left', 'right now', 'currently', 'current', 'my ', 'pressure', 'onboard', 'on board', 'loaded')
    in_tanks = bool(re.search(r'\b(?:in\s+(?:the\s+|my\s+)?tanks?)\b', low))
    live_cmp = bool(re.search(r'\b(?:above|below|over|under|exceed\w*|past|within)\s+(?:the\s+|its\s+)?(?:max\w*|limit|redline|cap\w*)\b|\b(?:is|are)\s+(?:the\s+|my\s+)?(?:engine\s+|current\s+)?(?:rpm|airspeed|speed|altitude|aoa|fuel|hydraulic)\b', low))
    has_cap = bool(re.search(r'\b(?:capacity|maximum|specs?|types?|grades?|modes?|features?)\b', low)) and not live_cmp and not in_tanks and not any(q in low for q in live_now)
    if any(k in low for k in help_terms) or has_cap:
        return ''
    state_q = low.endswith('?') or low.startswith(('what ', 'whats ', "what's ", 'how much ', 'how many ', 'are my ', 'is my ', 'is ', 'are ', 'check my '))
    state_nouns = ('fuel', 'altitude', 'airspeed', 'heading', 'rpm', 'aoa', 'missile', 'missiles', 'ammo', 'loadout', 'bingo', 'hydraulic')
    status_nouns = ('gear', 'flaps', 'hook', 'speedbrake', 'airbrake', 'lights', 'master arm', 'battery', 'canopy', 'radar')
    asks_status = low.startswith(('are my ', 'is my ', 'is ', 'are ', 'check my ')) and any(n in low for n in status_nouns)
    asks_live = state_q and (any(n in low for n in state_nouns) or asks_status)
    if not asks_live:
        return ''
    ans_low = answer_text.lower()
    honest = ('unavailable', 'not observed', 'no active', 'offline', 'not connected', 'cannot read', "can't read", 'unknown')
    if any(h in ans_low for h in honest) and not any(ch.isdigit() for ch in answer_text):
        return ''
    return 'Live simulator telemetry was not observed in this turn (no active cockpit reading). Connect to an active DCS flight or use /telemetry <topic> and /read <field_id>.'
