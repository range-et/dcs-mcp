def hook_state(profile: Path, kind: HookKind) -> Literal['current', 'outdated', 'missing']:
    target = profile / 'Scripts' / 'Hooks' / HOOK_FILES[kind]
    if not target.is_file():
        return 'missing'
    if target.read_bytes() == packaged_hook(kind):
        return 'current'
    return 'outdated'
