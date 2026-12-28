def match_local_shortcut(user_text: str, no_aa_radar: bool = False) -> tuple[str, str]:
    low = ' '.join(user_text.strip().lower().split())
    if not low:
        return ('', '')
    if re.search(r'\b(?:vector|heading\s+to|bearing\s+to|which\s+way\s+to|course\s+to|where\s+(?:is|are)\s+(?:the\s+)?(?:closest|nearest|home|base|carrier|bullseye|ip|bandit|bandits|bogey|wp\d*|batumi|vaziani|kobuleti|sukhumi|stennis|cvn))\b', low):
        tgt = 'bandit'
        for pat, val in ((r'\b(batumi|vaziani|kobuleti|sukhumi|stennis|cvn)\b', '__group__'),
                         (r'\b(?:home|base|airfield|divert|carrier|boat|mom)\b', 'home'),
                         (r'\bbullseye\b', 'bullseye'),
                         (r'\b(wp\d+|ip|st\d*|target|steerpoint)\b', '__group__')):
            m = re.search(pat, low)
            if m:
                tgt = m.group(1) if val == '__group__' else val
                break
        return ('vector', tgt)
    coach_mode = 'coach' if re.search(r'\b(?:walk\s+me\s+through|coach\s+me|teach\s+me|guide\s+me)\b', low) else 'auto'
    ctrl_hits = ((r'\b(?:next\s+step|advance\s+coach|next\s+checklist)\b', 'next||coach'),
                 (r'\b(?:skip\s+step|skip\s+checklist)\b', 'skip||coach'),
                 (r'\b(?:cancel\s+coach|stop\s+coach|cancel\s+checklist)\b', 'cancel||coach'),
                 (r'\b(?:do\s+the\s+checklist|finish\s+checklist|auto\s+finish\s+coach)\b', 'do_it||auto'))
    for pat, hint in ctrl_hits:
        if re.search(pat, low):
            return ('checklist', hint)
    proc_rules = ((r'\b(?:lock\s+(?:the\s+)?next\s+(?:target|bandit|bogey)|next\s+bandit|cycle\s+target|step\s+target)\b', 'lock_next_target', True),
                  (r'\b(?:lock\s+(?:him|them|target|bandit|bogey)\s*(?:up)?|radar\s+lock|aa\s+lock)\b', 'aa_lock', True),
                  (r'\b(?:dogfight\s+(?:setup|checklist)|bfm\s+setup)\b', 'bfm_dogfight', True),
                  (r'\b(?:carrier\s+launch|catapult\s+(?:launch|setup)|case\s*1\s+launch)\b', 'carrier_launch', False),
                  (r'\b(?:case\s*1\s+landing|landing\s+(?:setup|checklist)|prep\s+for\s+landing|approach\s+setup)\b', 'case1_landing', False),
                  (r'\b(?:cold\s+start\s*(?:setup|checklist)?|startup\s+checklist)\b', 'cold_start', False),
                  (r'\b(?:takeoff\s+(?:setup|checklist)|departure\s+checklist)\b', 'takeoff', False),
                  (r'\b(?:a2g\s+setup|air\s+to\s+ground\s+setup|strike\s+setup)\b', 'a2g_strike', False))
    for pat, proc, needs_rad in proc_rules:
        if re.search(pat, low):
            if needs_rad and no_aa_radar:
                return ('', '')
            return ('checklist', f'start|{proc}|{coach_mode}')
    return ('', '')
