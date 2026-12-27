def validate_manifest_url(url: str) -> str:
    cleaned = url.strip()
    parsed = urllib.parse.urlparse(cleaned)
    is_local_http = parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')
    if not parsed.netloc or parsed.username or parsed.password or (parsed.scheme != 'https' and not is_local_http):
        raise ValueError(f'Refusing invalid or non-HTTPS manifest URL: {cleaned!r}')
    return cleaned
