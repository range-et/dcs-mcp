def default_kokoro_dir() -> Path:
    base = os.environ.get('LOCALAPPDATA', '').strip()
    if base:
        return Path(base) / 'dcsctl' / 'models' / 'kokoro'
    return Path.home() / 'AppData' / 'Local' / 'dcsctl' / 'models' / 'kokoro'
