def launch_check(
    *,
    manifest_url: str = JOKER_MASTER_VERSION_URL,
    skip_remote: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> LaunchCheck:
    try:
        res = check_updates(
            manifest_url=manifest_url,
            skip_remote=skip_remote,
            honor_env_skip=True,
            timeout=timeout,
        )
        status: Literal['ok', 'info'] = 'ok' if res.status == 'up_to_date' else 'info'
        return LaunchCheck(name='Joker 2 version', status=status, detail=res.message)
    except (OSError, ValueError, RuntimeError, http.client.HTTPException, json.JSONDecodeError) as exc:
        safe = ''.join(' ' if (ord(c) < 0x20 or ord(c) >= 0x7F) else c for c in str(exc)).strip() or 'error'
        return LaunchCheck(name='Joker 2 version', status='info', detail=f'check skipped ({safe})')
