def is_valid_semver(value: str) -> bool:
    return bool(SEMVER_2_RE.match(value.strip()))
