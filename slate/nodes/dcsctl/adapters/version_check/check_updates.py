def check_updates(
    *,
    local_version: str | None = None,
    local_manifest: Path | None = None,
    manifest_url: str = JOKER_MASTER_VERSION_URL,
    skip_remote: bool = False,
    honor_env_skip: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> VersionCheckResult:
    safe_url = validate_manifest_url(manifest_url)
    if not math.isfinite(float(timeout)):
        raise ValueError('Invalid timeout.')
    if local_version is not None:
        cleaned = local_version.strip()
        if not is_valid_semver(cleaned):
            raise ValueError(f'Invalid local version: {local_version!r}')
        resolved_local = cleaned
    else:
        resolved_local = load_local_version(local_manifest)
    env_skip = honor_env_skip and os.environ.get(SKIP_UPDATE_CHECK_ENV, '').strip().lower() in ('1', 'true', 'yes')
    remote_manifest: VersionManifest | None = None
    fetch_error: str | None = None
    if not skip_remote and not env_skip:
        try:
            remote_manifest = fetch_remote_manifest(safe_url, timeout=timeout)
        except (OSError, ValueError, RuntimeError, http.client.HTTPException, json.JSONDecodeError) as exc:
            fetch_error = str(exc)
    return build_version_result(resolved_local, safe_url, remote_manifest, fetch_error)
