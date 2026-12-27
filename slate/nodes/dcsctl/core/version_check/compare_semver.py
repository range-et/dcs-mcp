def compare_semver(a: str, b: str) -> int:
    def _parse(raw: str) -> tuple[tuple[int, int, int], tuple[str, ...]]:
        cleaned = raw.strip()
        if not is_valid_semver(cleaned):
            raise ValueError(f'Invalid SemVer 2.0.0 version: {raw!r}')
        no_build = cleaned.lstrip('v').split('+', 1)[0]
        core, _, pre = no_build.partition('-')
        maj, min_, pat = core.split('.')
        return (int(maj), int(min_), int(pat)), (tuple(pre.split('.')) if pre else ())
    (ca, pa), (cb, pb) = _parse(a), _parse(b)
    if ca != cb:
        return -1 if ca < cb else 1
    if not pa and not pb:
        return 0
    if not pa:
        return 1
    if not pb:
        return -1
    for ia, ib in zip(pa, pb, strict=False):
        if ia == ib:
            continue
        na, nb = ia.isdigit(), ib.isdigit()
        if na and nb:
            return -1 if int(ia) < int(ib) else 1
        if na != nb:
            return -1 if na else 1
        return -1 if ia < ib else 1
    if len(pa) != len(pb):
        return -1 if len(pa) < len(pb) else 1
    return 0
