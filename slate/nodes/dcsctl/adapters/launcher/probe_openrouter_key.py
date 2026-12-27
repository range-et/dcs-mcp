def probe_openrouter_key(key: str, timeout: float = 5.0) -> LaunchCheck:
    stripped = key.strip()
    if not stripped:
        return LaunchCheck(name='OpenRouter auth', status='info', detail='no key configured')
    req = urllib.request.Request('https://openrouter.ai/api/v1/key', headers={'Authorization': f'Bearer {stripped}', 'User-Agent': 'dcsctl/1.0'})
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read(16384).decode('utf-8', errors='replace')).get('data', {})
            rem = data.get('limit_remaining')
            free = bool(data.get('is_free_tier', False))
            bal = f'${float(rem):.2f} remaining' if not isinstance(rem, bool) and isinstance(rem, (int, float)) else 'active'
            tier = 'free tier' if free else 'paid'
            return LaunchCheck(name='OpenRouter auth', status='ok', detail=f'valid ({tier}, {bal})')
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return LaunchCheck(name='OpenRouter auth', status='fail', detail='HTTP 401 (key invalid or expired; check OPENROUTER_API_KEY env var vs Settings)')
        return LaunchCheck(name='OpenRouter auth', status='fail', detail=f'HTTP {exc.code}')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return LaunchCheck(name='OpenRouter auth', status='info', detail=f'check skipped ({exc})')
