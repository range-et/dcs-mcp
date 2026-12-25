def infer_hud_tone(reply_text: str) -> HudTone:
    low = reply_text.lstrip(' \t\r\n\v\f').translate(str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'))
    error_prefixes = ('unavailable:', 'blocked:', 'command not confirmed:', 'openrouter', 'language model unavailable')
    if low.startswith(error_prefixes):
        return 'error'
    warn_terms = ('cancelled', 'no matching', 'not configured', 'unavailable', 'expired', 'timed out', 'did not accept', 'no speech')
    if any(term in low for term in warn_terms):
        return 'warn'
    return 'ok'
