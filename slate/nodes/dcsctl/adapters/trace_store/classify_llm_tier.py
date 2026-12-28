def classify_llm_tier(provider: str, model: str) -> str:
    p = provider.strip().lower()
    m = model.strip().lower()
    if p in ('zero_llm', 'fast_path', 'slash', 'solver'):
        return 'zero_llm'
    if p == 'lfm':
        return 'local_lfm'
    if any(tok in m for tok in ('mini', 'flash', 'haiku', 'nano', 'free', 'small', 'lite', '1.2b', '3b', '7b', '8b')):
        return 'cloud_mini'
    return 'frontier'
