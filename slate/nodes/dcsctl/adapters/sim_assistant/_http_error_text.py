def _http_error_text(code: int) -> str:
    if code == 401:
        return 'OpenRouter rejected the API key (HTTP 401: invalid or expired). Update OPENROUTER_API_KEY or save a new key in Settings.'
    if code == 402:
        return 'OpenRouter returned HTTP 402 (insufficient credits). Switch to a free model or add credits.'
    return f'OpenRouter returned HTTP {code}. Check model and provider settings.'
