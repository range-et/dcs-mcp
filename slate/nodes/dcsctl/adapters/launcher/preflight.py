def preflight(home: Path, profile: Path, settings: ChatSettings, *, dcs_running: bool, check_only: bool, lfm_root: Path) -> list[LaunchCheck]:
    checks: list[LaunchCheck] = []
    if profile.is_dir():
        checks.append(LaunchCheck(name='DCS profile', status='ok', detail=str(profile)))
        checks.append(
            LaunchCheck(name='DCS-BIOS', status='ok', detail='installed')
            if dcs_bios_installed(profile)
            else LaunchCheck(name='DCS-BIOS', status='fail', detail=f'not found; install it from {BIOS_URL}')
        )
        checks.extend(
            ensure_hook(profile, kind, dcs_running=dcs_running, check_only=check_only)
            for kind in HOOK_KINDS
        )
    else:
        checks.append(LaunchCheck(name='DCS profile', status='fail', detail=f'{profile} not found; pass --dcs-dir or set the profile in Settings'))
    key = credentials.status(home)
    checks.append(
        LaunchCheck(name='OpenRouter key', status='ok', detail=f"configured ({key['source']})")
        if key['configured']
        else LaunchCheck(name='OpenRouter key', status='info', detail='missing; set OPENROUTER_API_KEY or save a key in Settings')
    )
    checks.append(local_model_check(lfm_root, wanted=settings.local_interpreter == 'lfm', check_only=check_only))
    checks.append(
        LaunchCheck(name='Cockpit commands', status='ok', detail='enabled')
        if settings.commands_enabled
        else LaunchCheck(name='Cockpit commands', status='info', detail='off; enable them in Settings to let Joker operate the aircraft')
    )
    checks.append(LaunchCheck(name='DCS', status='info', detail='running' if dcs_running else 'not running; start a single-player mission'))
    return checks
