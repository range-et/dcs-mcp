def resolve_profile(explicit: Path | None, saved: str) -> Path:
    if explicit is not None:
        return explicit
    if saved.strip():
        return Path(saved.strip())
    env_dir = os.environ.get('DCS_PROFILE_DIR', '').strip()
    if env_dir:
        return Path(env_dir)
    try:
        return saved_games_dir() / 'DCS'
    except DcsctlError:
        return Path.home() / 'Saved Games' / 'DCS'
