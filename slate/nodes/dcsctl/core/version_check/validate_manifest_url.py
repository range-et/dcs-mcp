def validate_manifest_url(url: str) -> str:
    cleaned = url.strip()
    if '@' in cleaned:
        raise ValueError('Refusing manifest URL with embedded credentials.')
    if not cleaned or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in cleaned):
        raise ValueError('Refusing invalid or non-HTTPS manifest URL.')
    try:
        parsed = urllib.parse.urlparse(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f'Refusing invalid or non-HTTPS manifest URL: {cleaned!r}') from exc
    is_local_http = parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost', '::1')
    if not parsed.hostname or port == 0 or (parsed.scheme != 'https' and not is_local_http):
        raise ValueError(f'Refusing invalid or non-HTTPS manifest URL: {cleaned!r}')
    return cleaned
