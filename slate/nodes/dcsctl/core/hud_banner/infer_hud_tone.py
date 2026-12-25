def infer_hud_tone(reply_text: str) -> HudTone:
    i = 0
    while i < len(reply_text) and (ord(reply_text[i]) == 32 or 9 <= ord(reply_text[i]) <= 13):
        i += 1
    low = ''.join(c.lower() if c.isascii() else c for c in reply_text[i:])
    error_prefixes = ('unavailable:', 'blocked:', 'command not confirmed:', 'openrouter', 'language model unavailable')
    if low.startswith(error_prefixes):
        return 'error'
    warn_terms = ('cancelled', 'no matching', 'not configured', 'unavailable', 'expired', 'timed out', 'did not accept', 'no speech')
    if any(term in low for term in warn_terms):
        return 'warn'
    return 'ok'
