def is_mechanical_lock_mismatch(user_text: str, control_label: str) -> str:
    u = user_text.lower().strip()
    lbl = control_label.lower()
    u_bare = u.rstrip('.!? ')
    combat_lock = bool(re.search(r'\b(?:lock\s+(?:on(?:\s*to)?\s+)?(?:the\s+|a\s+|an\s+)?(?:him|her|them|that|this|up|on|bandit|bogey|target|enemy|hostile|plane|jet)|radar\s+lock|target\s+lock|acquire\s+(?:the\s+)?(?:target|lock|him|bandit))\b', u)) or u_bare in ('lock', 'lock up', 'lock him up', 'lock that guy', 'lock on')
    if not combat_lock:
        return ''
    mech_words = ('throttle', 'propeller', 'mixture', 'canopy', 'tailwheel', 'tail wheel', 'locking lever', 'harness')
    is_tdc = 'designator' in lbl or 'tdc' in lbl
    if not is_tdc and any(m in lbl for m in mech_words) and not any(m in u for m in mech_words):
        return 'mechanical_lock_mismatch'
    fire_words = ('gun fire', 'weapon fire', 'fire gun', 'weapon release', 'fire cannon', 'trigger')
    if any(f in lbl for f in fire_words) and not re.search(r'\b(?:fire|shoot|pickle|release|fox)\b', u):
        return 'lock_weapon_fire_mismatch'
    return ''
