def ensure_hook(profile: Path, kind: HookKind, *, dcs_running: bool, check_only: bool) -> LaunchCheck:
    name = HOOK_NAMES[kind]
    state = hook_state(profile, kind)
    if state == 'current':
        return LaunchCheck(name=name, status='ok', detail='installed and current')
    if dcs_running:
        return LaunchCheck(name=name, status='fail', detail=f'{state}; close DCS, then run joker2 up again')
    if check_only:
        return LaunchCheck(name=name, status='fail', detail=f'{state}; run joker2 up to install it')
    try:
        hook_install.change(profile, packaged_hook(kind), kind=kind)
    except (DcsctlError, OSError) as exc:
        return LaunchCheck(name=name, status='fail', detail=f'could not install: {exc}')
    return LaunchCheck(name=name, status='ok', detail='installed' if state == 'missing' else 'updated to this version')
