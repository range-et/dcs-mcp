def load_keybind_map(profile: Path, aircraft: str) -> dict[str, tuple[str, ...]]:
    merged: dict[str, list[str]] = {}
    removed_combos: set[tuple[str, str]] = set()

    def append_unique(cmd: str, combos: tuple[str, ...] | list[str]) -> None:
        key = ' '.join(cmd.lower().split())
        if key and combos:
            bucket = merged.setdefault(key, [])
            bucket.extend(c for c in combos if c and c not in bucket and (key, c) not in removed_combos)

    try:
        root = Path(dcs_runtime.find_install().path)
        for p in _default_lua_paths(root, aircraft):
            for cmd, cb in parse_default_lua_bindings(p.read_text(encoding='utf-8', errors='replace')).items():
                append_unique(cmd, cb)
    except (DcsctlError, OSError):
        pass

    low = aircraft.lower()
    allowed_dirs = {'default', low, low.replace('-', ''), low.split('_', 1)[0]}
    if aircraft.upper().startswith('F-14'):
        allowed_dirs |= {'f-14', 'f14', 'f-14-pilot', 'f-14b-pilot', 'f-14bu-pilot', 'f-14bucommon'}
    if '18' in low or 'hornet' in low:
        allowed_dirs |= {'fa-18c', 'fa-18c_hornet', 'fa18c', 'f-18c'}
    if aircraft.upper().startswith('MIG-29'):
        allowed_dirs |= {'mig-29', 'mig-29a', 'mig-29c', 'mig-29g'}
    input_root = profile / 'Config/Input'
    if input_root.is_dir():
        for subdir in input_root.iterdir():
            if subdir.is_dir() and subdir.name.lower() in allowed_dirs:
                for diff_file in [*subdir.glob('*.diff.lua'), *subdir.glob('*/*.diff.lua')]:
                    try:
                        doc = lua_data.parse(diff_file.read_text(encoding='utf-8', errors='replace'))
                        if isinstance(doc.value, dict):
                            raw = {str(k): v for k, v in doc.value.items()}
                            dev = diff_file.stem.removesuffix('.diff').split('{', 1)[0].strip()
                            for cmd, rem in parse_diff_lua_removals(raw, dev).items():
                                for c in rem:
                                    removed_combos.add((cmd, c))
                                if cmd in merged:
                                    merged[cmd] = [x for x in merged[cmd] if x not in rem]
                            for cmd, cb in parse_diff_lua_bindings(raw, dev).items():
                                for c in cb:
                                    removed_combos.discard((cmd, c))
                                append_unique(cmd, cb)
                    except (DcsctlError, OSError, UnicodeError, ValueError):
                        pass

    try:
        for b in catalog_tools.cached_bindings(profile, aircraft):
            if b.combos:
                append_unique(b.description, [c for c in b.combos.split('; ') if c])
    except (DcsctlError, OSError):
        pass

    return {k: tuple(v) for k, v in merged.items() if v}
