def classify_trace_outcome(reply_text: str) -> str:
    low = reply_text.strip().lower()
    if low.startswith('blocked:') or 'command not confirmed:' in low or 'not enabled' in low or 'no command sent' in low or 'repeat call required' in low:
        return 'blocked'
    if 'not observed' in low or 'not configured' in low or 'unavailable' in low or 'http 401' in low or 'http 402' in low:
        return 'unavailable'
    if 'please choose' in low or 'reply with' in low or 'available:' in low:
        return 'clarification'
    return 'ok'
