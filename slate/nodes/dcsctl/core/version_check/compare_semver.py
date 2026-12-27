def compare_semver(a: str, b: str) -> int:
    def _parts(raw: str) -> tuple[int, int, int]:
        cleaned = raw.strip()
        if not is_valid_semver(cleaned):
            raise ValueError(f'Invalid SemVer 2.0.0 version: {raw!r}')
        core = cleaned.lstrip('v').split('+', 1)[0].split('-', 1)[0]
        maj, min_, pat = core.split('.')
        return (int(maj), int(min_), int(pat))
    pa, pb = _parts(a), _parts(b)
    if pa < pb:
        return -1
    if pa > pb:
        return 1
    return 0
