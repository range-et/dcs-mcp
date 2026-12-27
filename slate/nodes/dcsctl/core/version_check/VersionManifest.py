class VersionManifest(StrictModel):
    joker_version: str
    schema_version: int | None = None
    min_compatible_version: str | None = None
    release_url: str = JOKER_DEFAULT_RELEASE_URL
