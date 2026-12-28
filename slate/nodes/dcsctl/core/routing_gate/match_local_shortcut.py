def match_local_shortcut(user_text: str, no_aa_radar: bool = False) -> tuple[str, str]:
    low = ' '.join(user_text.strip().split()).lower()
    if not low:
        return ('', '')
    if re.search(r'\b(?:vector|heading\s+to|bearing\s+to|which\s+way\s+to|course\s+to|where\s+(?:is|are)\s+(?:the\s+)?(?:closest|nearest|home|base|carrier|boat|bullseye|ip|bandit|bandits|bogey|wp\s*\d*|waypoint\s*\d*))\b', low):
        clean = re.sub(r'[?!.]+$', '', low)
        norm_wp = re.sub(r'\b(?:waypoint|wp)\s+(\d+)\b', r'wp\1', re.sub(r'\b(?:steerpoint|sp)\s+(\d+)\b', r'sp\1', clean))
        tgt = ''
        for pat, val in ((r'\b(?:carrier|boat|mom|mother|stennis|cvn)\b', 'carrier'),
                         (r'\b(?:home|base|airfield|airport|runway|divert)\b', 'home'),
                         (r'\bbullseye\b', 'bullseye'),
                         (r'\b(wp\d+|sp\d+|ip|st\d*|steerpoint)\b', '__group__'),
                         (r'\b(?:bandit|bandits|bogey|enemy|hostile|threat)\b', 'bandit')):
            m = re.search(pat, norm_wp)
            if m:
                tgt = m.group(1) if val == '__group__' else val
                break
        if not tgt:
            md = re.search(r'\b(?:vector(?:\s+me)?|heading|bearing|which\s+way|course)\s+to\s+(?:the\s+)?([a-z0-9][a-z0-9\s-]{1,28})$', norm_wp)
            tgt = md.group(1).strip() if md else ('bandit' if re.search(r'\b(?:closest|nearest)\s*(?:target|contact|aircraft|plane|jet|fighter)?$', norm_wp) else '')
        if tgt:
            return ('vector', tgt)
    coach_mode = 'coach' if re.search(r'\b(?:walk\s+me\s+through|coach\s+me|teach\s+me|guide\s+me|how\s+do\s+i)\b', low) else 'auto'
    ctrl_hits = ((r'\b(?:next\s+step|advance\s+coach|next\s+checklist)\b', 'next||coach'),
                 (r'\b(?:skip\s+step|skip\s+checklist)\b', 'skip||coach'),
                 (r'\b(?:cancel\s+(?:the\s+)?(?:coach|checklist)|stop\s+(?:the\s+)?(?:coach|checklist))\b', 'cancel||coach'),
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
    unlock_q = bool(re.search(r'\b(?:break|drop|cancel|clear|unlock|release|lose|lost|off|undesignate)\b', low))
    for pat, proc, needs_rad in proc_rules:
        if re.search(pat, low):
            if (needs_rad and no_aa_radar) or (unlock_q and proc in ('aa_lock', 'lock_next_target')):
                return ('', '')
            return ('checklist', f'start|{proc}|{coach_mode}')
    return ('', '')
