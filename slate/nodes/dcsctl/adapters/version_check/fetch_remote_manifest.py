def fetch_remote_manifest(
    manifest_url: str = JOKER_MASTER_VERSION_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> VersionManifest:
    safe_url = validate_manifest_url(manifest_url)
    raw_t = float(timeout)
    if not math.isfinite(raw_t):
        raise ValueError('Invalid timeout.')
    clamped = max(MIN_TIMEOUT_SECONDS, min(MAX_TIMEOUT_SECONDS, raw_t))
    req = urllib.request.Request(
        safe_url,
        headers={'Accept': 'application/json', 'User-Agent': 'joker2-version-check/1'},
        method='GET'
    )
    handlers: list[urllib.request.BaseHandler] = (
        [NoRedirect(), urllib.request.ProxyHandler({})]
        if safe_url.startswith('http://')
        else [NoRedirect()]
    )
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=clamped) as resp:
            cl = resp.headers.get('Content-Length')
            if cl is not None and cl.isdigit() and int(cl) > MAX_MANIFEST_BYTES:
                raise ValueError(f'Manifest exceeds {MAX_MANIFEST_BYTES} byte cap.')
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(4096)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MANIFEST_BYTES:
                    raise ValueError(f'Manifest exceeds {MAX_MANIFEST_BYTES} byte cap.')
                chunks.append(chunk)
            raw_text = b''.join(chunks).decode('utf-8')
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise RuntimeError(f'HTTP {code}') from exc
    return parse_version_manifest(raw_text)
