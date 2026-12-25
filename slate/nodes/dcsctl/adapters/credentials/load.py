def load(home: Path) -> str:
    environment = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if environment:
        return environment
    path = home / "providers.json"
    if not path.exists():
        return ""
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data.get("openrouter_api_key", "")
    if not isinstance(value, str):
        raise ValueError("Invalid local provider configuration.")
    return value.strip()
