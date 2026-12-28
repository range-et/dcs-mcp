def clean_transcript(text: str) -> str:
    collapsed = re.sub(r'\s+', ' ', text).strip()
    if not collapsed or collapsed.lower() in _SILENCE_TOKENS:
        return ''
    fixes = (
        (r'\bbrake\s+lock\b', 'break lock'),
        (r'\blockup\b', 'lock up'),
        (r'\bbandages?\b', 'bandits'),
        (r'\bthe\s+mix\b', 'the MiGs'),
        (r'\bvector\s+me(?:ter|et)\b', 'vector me to'),
        (r'\b(?:wear|vera),?\s+(?:the\s+|are\s+the\s+)?bandits?\b', 'where are the bandits'),
        (r'\bair\s+breaks?\b', 'airbrake'),
        (r'\bspeed\s+breaks?\b', 'speedbrake'),
        (r'\bwheel\s+breaks?\b', 'wheel brakes'),
        (r'\bills(?=\s+(?:button|mode|frequency|channel|approach|on|off|switch)\b)', 'ILS'),
        (r'\bfox[\s-]*(?:one|1)\b', 'fox 1'),
        (r'\bfox[\s-]*(?:two|to|too|2)\b', 'fox 2'),
        (r'\bfox[\s-]*(?:three|3)\b', 'fox 3'),
        (r'\blantern\b', 'lantirn'),
        (r'\bunsto\b', 'unstow'),
        (r'\bat\s*flier\b|\batflier\b', 'atflir'),
        (r'\bshk\s*val\s*on\b|\bskval\s*on\b|\bshk\s*valon\b', 'shkval on'),
        (r'\bshk\s*val\b|\bskval\b', 'shkval')
    )
    for pat, rep in fixes:
        collapsed = re.sub(pat, rep, collapsed, flags=re.IGNORECASE)
    return collapsed[:8000]
