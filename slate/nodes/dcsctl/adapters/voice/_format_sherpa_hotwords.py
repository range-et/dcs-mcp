def _format_sherpa_hotwords(
    words: Sequence[str],
    upper_vocab: bool = False,
    valid_chars: frozenset[str] | None = None,
) -> str:
    dig = {'0':'zero','1':'one','2':'two','3':'three','4':'four','5':'five','6':'six','7':'seven','8':'eight','9':'nine'}
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        raw = ''.join((' ' if c in '-_/.,:' else (f' {dig[c]} ' if c in dig else c)) for c in w)
        cleaned = ' '.join(raw.split())
        if not cleaned:
            continue
        if upper_vocab:
            cleaned = cleaned.upper()
        if valid_chars is not None and any(ch != ' ' and ch not in valid_chars for ch in cleaned):
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return '/'.join(out)
