def _source_hashes() -> dict[str, str]:
    package = Path(__file__).resolve().parent.parent
    return {
        str(p.relative_to(package)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in package.rglob("*")
        if p.suffix in (".py", ".lua")
    }
