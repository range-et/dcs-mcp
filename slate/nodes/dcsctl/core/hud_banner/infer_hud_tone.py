def infer_hud_tone(reply_text: str) -> HudTone:
    rest = re.sub(r'^[ \t\n\v\f\r]+', '', reply_text)
    low = ''.join(c.lower() if c.isascii() else c for c in rest)
    error_prefixes = ('unavailable:', 'blocked:', 'command not confirmed:', 'openrouter', 'language model unavailable')
    if low.startswith(error_prefixes):
        return 'error'
    warn_terms = ('cancelled', 'no matching', 'not configured', 'unavailable', 'expired', 'timed out', 'did not accept', 'no speech', 'repeat call required')
    if any(term in low for term in warn_terms):
        return 'warn'
    return 'ok'
