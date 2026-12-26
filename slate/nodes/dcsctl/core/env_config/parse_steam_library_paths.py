def parse_steam_library_paths(vdf_text: str) -> tuple[Path, ...]:
    paths: list[Path] = []
    seen: set[str] = set()
    for m in re.finditer(r'"path"\s+"([^"]+)"', vdf_text):
        raw = m.group(1).replace('\\\\', '\\').strip()
        key = raw.lower()
        if not raw or key in seen:
            continue
        seen.add(key)
        paths.append(Path(raw))
    return tuple(paths)
