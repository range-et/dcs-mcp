def classify_llm_tier(provider: str, model: str) -> str:
    p = provider.strip().lower()
    m = model.strip().lower()
    if p in ('zero_llm', 'fast_path', 'slash', 'solver'):
        return 'zero_llm'
    if p == 'lfm':
        return 'local_lfm'
    if any(tok in m for tok in ('mini', 'flash', 'haiku', 'nano', ':free', '/free', 'small', 'lite')) or bool(re.search(r'(?<!\d)(?:1\.2|3|7|8)b\b', m)):
        return 'cloud_mini'
    return 'frontier'
