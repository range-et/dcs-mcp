def build_version_result(
    local_version: str,
    manifest_url: str,
    remote_manifest: VersionManifest | None,
    fetch_error: str | None = None,
) -> VersionCheckResult:
    local_clean = local_version.strip()
    remote_ver = remote_manifest.joker_version.strip() if remote_manifest is not None else ''
    status = evaluate_version_status(local_clean, remote_ver)
    release_url = remote_manifest.release_url if remote_manifest is not None else JOKER_DEFAULT_RELEASE_URL
    min_compat = remote_manifest.min_compatible_version if remote_manifest is not None else None
    schema_ver = remote_manifest.schema_version if remote_manifest is not None else None
    if status == 'update_available':
        breaking = ' [breaking update]' if min_compat is not None and compare_semver(local_clean, min_compat) < 0 else ''
        message = f'Update available: Joker 2 {remote_ver} is out (local {local_clean}){breaking} - {release_url}'
    elif status == 'offline':
        raw_err = fetch_error if fetch_error else 'skipped'
        reason = ''.join(' ' if (ord(c) < 0x20 or ord(c) >= 0x7F) else c for c in raw_err).strip() or 'skipped'
        message = f'Update check offline ({reason}); local Joker 2 is {local_clean}.'
    else:
        message = f'Joker 2 is up to date ({local_clean}).'
    return VersionCheckResult(
        ok=(status == 'up_to_date'),
        status=status,
        local_version=local_clean,
        remote_version=(remote_ver or None),
        remote_schema_version=schema_ver,
        min_compatible_version=min_compat,
        manifest_url=manifest_url,
        release_url=release_url,
        update_available=(status == 'update_available'),
        message=message,
        fetch_error=fetch_error,
    )
