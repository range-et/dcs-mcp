def default_lfm_root() -> Path:
    base = os.environ.get('LOCALAPPDATA', '').strip()
    if base:
        return Path(base) / 'dcsctl' / 'lfm'
    return Path.home() / 'AppData' / 'Local' / 'dcsctl' / 'lfm'
