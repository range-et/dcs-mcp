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
    is_http = urllib.parse.urlparse(safe_url).scheme == 'http'
    handlers: list[urllib.request.BaseHandler] = (
        [NoRedirect(), urllib.request.ProxyHandler({})]
        if is_http
        else [NoRedirect()]
    )
    opener = urllib.request.build_opener(*handlers)
    deadline = time.monotonic() + clamped
    try:
        with opener.open(req, timeout=clamped) as resp:
            cl = resp.headers.get('Content-Length')
            cl_clean = cl.strip() if cl is not None else ''
            if cl_clean.isascii() and cl_clean.isdigit() and int(cl_clean) > MAX_MANIFEST_BYTES:
                raise ValueError(f'Manifest exceeds {MAX_MANIFEST_BYTES} byte cap.')
            read_fn = getattr(resp, 'read1', resp.read)
            chunks: list[bytes] = []
            total = 0
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError('Manifest download timed out.')
                sock = getattr(getattr(getattr(resp, 'fp', None), 'raw', None), '_sock', None)
                if sock is not None and sock.fileno() != -1:
                    sock.settimeout(max(0.05, rem))
                chunk = read_fn(4096)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MANIFEST_BYTES:
                    raise ValueError(f'Manifest exceeds {MAX_MANIFEST_BYTES} byte cap.')
                chunks.append(chunk)
            raw_text = b''.join(chunks).decode('utf-8-sig')
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise RuntimeError(f'HTTP {code}') from exc
    except http.client.HTTPException as exc:
        raise RuntimeError(f'HTTP error: {exc}') from exc
    return parse_version_manifest(raw_text)
