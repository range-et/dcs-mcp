class VersionCheckResult(StrictModel):
    ok: bool
    status: VersionStatus
    local_version: str
    remote_version: str | None = None
    remote_schema_version: int | None = None
    min_compatible_version: str | None = None
    manifest_url: str = JOKER_MASTER_VERSION_URL
    release_url: str = JOKER_DEFAULT_RELEASE_URL
    update_available: bool = False
    message: str
    fetch_error: str | None = None
