def lfm_ready(timeout: float = 1.0) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f'http://{LFM_HOST}:{LFM_PORT}/health', timeout=timeout) as response:
            return bool(response.status == 200)
    except (OSError, ValueError):
        return False
