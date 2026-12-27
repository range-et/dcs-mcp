def parse_dotenv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export '):
            line = line[7:].strip()
        if '=' not in line:
            continue
        key, val = line.split('=', 1)
        key = key.strip()
        val = val.strip()
        if not key or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            continue
        if val and val[0] in ('"', "'"):
            q = val[0]
            m = re.match(rf'^{q}(.*?){q}(?:\s+#.*)?$', val)
            if m:
                val = m.group(1)
        elif ' #' in val:
            val = val.split(' #', 1)[0].strip()
        out[key] = val
    return out
