def _remember(key: tuple[str, str], prompt: Prompt) -> None:
    with _lock:
        for old in [k for k, p in _pending.items() if p.expires < time.monotonic()]:
            del _pending[old]
        if len(_pending) >= 100:
            del _pending[next(iter(_pending))]
        _pending[key] = prompt
