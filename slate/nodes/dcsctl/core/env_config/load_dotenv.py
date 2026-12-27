def load_dotenv(path: Path | None = None) -> dict[str, str]:
    target = path if path is not None else (Path.cwd() / '.env')
    if not target.is_file():
        return {}
    try:
        raw = target.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return {}
    parsed = parse_dotenv(raw)
    loaded: dict[str, str] = {}
    for k, v in parsed.items():
        if v and k not in os.environ:
            os.environ[k] = v
            loaded[k] = v
    return loaded
