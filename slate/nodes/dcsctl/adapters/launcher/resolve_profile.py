def resolve_profile(explicit: Path | None, saved: str) -> Path:
    if explicit is not None:
        return explicit
    if saved.strip():
        return Path(saved.strip())
    try:
        return saved_games_dir() / 'DCS'
    except DcsctlError:
        return Path.home() / 'Saved Games' / 'DCS'
