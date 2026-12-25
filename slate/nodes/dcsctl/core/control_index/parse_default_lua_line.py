def parse_default_lua_line(line: str) -> tuple[str, tuple[str, ...]]:
    stripped = line.strip()
    if stripped.startswith('--') or 'combos' not in stripped or 'name' not in stripped:
        return ('', ())

    name_match = re.search(r"name\s*=\s*(?:_\()?['\"]([^'\"]+)['\"]", stripped)
    c_idx = stripped.find('combos')
    n_idx = stripped.find('name')

    if not name_match or c_idx >= n_idx:
        return ('', ())

    combos_part = stripped[c_idx:n_idx]
    key_matches = list(re.finditer(r"key\s*=\s*['\"]([^'\"]+)['\"]", combos_part))

    if not key_matches:
        return ('', ())

    unique: list[str] = []
    for i, m in enumerate(key_matches):
        k = m.group(1).strip()
        if not k:
            continue
        end = key_matches[i + 1].start() if i + 1 < len(key_matches) else len(combos_part)
        seg = combos_part[m.end():end]
        rm = re.search(r'reformers\s*=\s*\{([^}]*)\}', seg)
        refs = [r.strip().strip("'\"") for r in rm.group(1).split(',') if r.strip()] if rm else []
        cb = format_combo(k, refs, 'Keyboard')
        if cb not in unique:
            unique.append(cb)

    return ((' '.join(name_match.group(1).lower().split()), tuple(unique))) if unique else ('', ())
