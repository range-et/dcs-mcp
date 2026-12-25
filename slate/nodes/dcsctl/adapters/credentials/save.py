def save(home: Path, key: str) -> None:
    stripped = key.strip()
    if not stripped:
        return None

    providers_dir = home
    providers_dir.mkdir(parents=True, exist_ok=True)

    tmp_path = home / 'providers.tmp'
    json_path = home / 'providers.json'

    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump({"openrouter_api_key": stripped}, f)

    tmp_path.replace(json_path)
    return None
