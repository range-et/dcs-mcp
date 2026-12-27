def load_local_version(manifest_path: Path | None = None) -> str:
    if manifest_path is not None:
        raw = manifest_path.read_text(encoding='utf-8')
    else:
        raw = files('dcsctl').joinpath('assets', 'version.json').read_text(encoding='utf-8')
    return parse_version_manifest(raw).joker_version
