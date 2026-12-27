def launch_check(
    *,
    manifest_url: str = JOKER_MASTER_VERSION_URL,
    skip_remote: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> LaunchCheck:
    try:
        res = check_updates(manifest_url=manifest_url, skip_remote=skip_remote, timeout=timeout)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return LaunchCheck(name='Joker 2 version', status='info', detail=f'check skipped ({exc})')
    status: Literal['ok', 'info'] = 'ok' if res.status == 'up_to_date' else 'info'
    return LaunchCheck(name='Joker 2 version', status=status, detail=res.message)
