def clean_transcript(text: str) -> str:
    collapsed = re.sub(r'\s+', ' ', text).strip()
    if not collapsed or collapsed.lower() in _SILENCE_TOKENS:
        return ''
    fixes = (
        (r'\bbrake\s+lock\b', 'break lock'),
        (r'\bair\s+breaks?\b', 'airbrake'),
        (r'\bspeed\s+breaks?\b', 'speedbrake'),
        (r'\bwheel\s+breaks?\b', 'wheel brakes'),
        (r'\bills(?=\s+(?:button|mode|frequency|channel|approach|on|off|switch)\b)', 'ILS')
    )
    for pat, rep in fixes:
        collapsed = re.sub(pat, rep, collapsed, flags=re.IGNORECASE)
    return collapsed[:8000]
