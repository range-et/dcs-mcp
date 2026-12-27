def evaluate_version_status(local_version: str, remote_version: str) -> VersionStatus:
    if not is_valid_semver(local_version):
        raise ValueError(f'Invalid local version: {local_version!r}')
    if not remote_version.strip():
        return 'offline'
    if compare_semver(remote_version, local_version) > 0:
        return 'update_available'
    return 'up_to_date'
