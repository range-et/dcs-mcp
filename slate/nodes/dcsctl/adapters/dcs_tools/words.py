def words(text: str) -> list[str]:
    s = text.lower()
    s = re.sub(r'\bair[\s-]+to[\s-]+ground\b|\ba[-/]g\b', ' ag ', s)
    s = re.sub(r'\bair[\s-]+to[\s-]+air\b|\ba[-/]a\b', ' aa ', s)
    s = re.sub(r'\ba/p\b', ' ap ', s)
    s = re.sub(r'\bltd/r\b', ' ltdr ', s)
    return [w[:-1] if len(w) > 3 and w.endswith('s') else w for w in re.findall(r'[a-z0-9]+', s)]
