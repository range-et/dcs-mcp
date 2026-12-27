def parse_version_manifest(raw_text: str) -> VersionManifest:
    try:
        data = TypeAdapter(dict[str, object]).validate_json(raw_text)
    except ValidationError as exc:
        raise ValueError('Manifest JSON must be an object.') from exc

    raw_ver = data.get('jokerVersion')
    if not isinstance(raw_ver, str) or not is_valid_semver(raw_ver):
        raise ValueError('jokerVersion must be a valid SemVer 2.0.0 string.')

    raw_schema = data.get('schemaVersion')
    schema_version = (
        raw_schema
        if isinstance(raw_schema, int) and not isinstance(raw_schema, bool) and raw_schema > 0
        else None
    )

    raw_min = data.get('minCompatibleVersion')
    min_compat = (
        raw_min.strip()
        if isinstance(raw_min, str) and is_valid_semver(raw_min)
        else None
    )

    release_url = JOKER_DEFAULT_RELEASE_URL
    raw_rel = data.get('releaseUrl')
    if isinstance(raw_rel, str):
        cand = raw_rel.strip()
        if cand and not any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in cand):
            try:
                rp = urllib.parse.urlparse(cand)
                rport = rp.port
            except ValueError:
                rp = None
                rport = 0
            if rp is not None and rp.scheme == 'https' and rp.hostname and '@' not in rp.netloc and rport != 0:
                release_url = cand

    return VersionManifest(
        joker_version=raw_ver.strip(),
        schema_version=schema_version,
        min_compatible_version=min_compat,
        release_url=release_url,
    )
