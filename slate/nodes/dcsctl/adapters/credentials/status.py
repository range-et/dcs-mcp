def status(home: Path) -> dict[str, str | bool]:
    env_key = os.environ.get('OPENROUTER_API_KEY', '').strip()
    if env_key:
        return {'configured': True, 'source': 'environment'}

    saved_key = load(home).strip()
    if saved_key:
        return {'configured': True, 'source': 'saved'}

    return {'configured': False, 'source': 'missing'}
