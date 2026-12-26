def local_model_check(root: Path, *, wanted: bool, check_only: bool) -> LaunchCheck:
    name = 'Local model (LFM)'
    address = f'{LFM_HOST}:{LFM_PORT}'
    if lfm_listening():
        return LaunchCheck(
            name=name,
            status='ok',
            detail=f'running on {address}' if wanted else f'running on {address}; choose local interpreter lfm in Settings to use it'
        )
    paths = lfm_files(root)
    if paths is None:
        return LaunchCheck(
            name=name,
            status='info',
            detail='not installed (optional); see docs/chat.md#running-lfm-locally'
        )
    if not wanted:
        return LaunchCheck(
            name=name,
            status='info',
            detail='installed; choose local interpreter lfm in Settings to start it here'
        )
    if check_only:
        return LaunchCheck(
            name=name,
            status='info',
            detail='installed, not running; joker2 up starts it'
        )
    try:
        pid = start_lfm(paths[0], paths[1], root)
    except OSError as exc:
        return LaunchCheck(
            name=name,
            status='fail',
            detail=f'could not start: {exc}'
        )
    return LaunchCheck(
        name=name,
        status='ok',
        detail=f'started (PID {pid}); logs in {root}'
    )
