def _default_lua_paths(install_root: Path, aircraft: str, saved_games_dir: Path | None = None) -> list[Path]:
    low = aircraft.lower()
    match_keys = {low, low.replace('-', '')}
    if '_fc' not in low:
        base = low.split('_', 1)[0]
        match_keys |= {base, base.replace('-', '')}

    if aircraft.upper().startswith('F-14'):
        match_keys |= {'f-14', 'f14', 'f-14-pilot', 'f-14b-pilot', 'f-14bu-pilot', 'f-14bucommon'}
    if '18' in low or 'hornet' in low:
        match_keys |= {'fa-18c', 'fa-18c_hornet', 'fa18c', 'f-18c'}
    if '16' in low or 'viper' in low:
        match_keys |= {'f-16c', 'f-16c_50', 'f16c'}
    if aircraft.upper().startswith('MIG-29'):
        match_keys |= {'mig-29', 'mig-29a', 'mig-29c', 'mig-29g'}
    if low in ('f-5e_fc', 'f-5e-3_fc'):
        match_keys |= {'f-5e_fc', 'f-5e-3_fc'}
    if low in ('f-86_fc', 'f-86f_fc'):
        match_keys |= {'f-86_fc', 'f-86f_fc'}

    candidates = [
        install_root / 'Config/Input/Aircrafts/base_keyboard_binding.lua',
        install_root / 'Config/Input/Aircrafts/common_keyboard_binding.lua',
        install_root / 'Config/Input/Aircrafts/Common/keyboard/default.lua',
    ]

    roots = [r for r in (install_root, saved_games_dir) if r is not None]

    for root in roots:
        for p in sorted(root.glob('Mods/aircraft/*/Input/keyboard/default.lua')):
            if p.parents[2].name.lower() in match_keys:
                candidates.append(p)
        for p in sorted(root.glob('Mods/aircraft/*/Input/*/keyboard/default.lua')):
            if p.parents[1].name.lower() in match_keys or p.parents[3].name.lower() in match_keys:
                candidates.append(p)

    seen: set[Path] = set()
    result: list[Path] = []
    for c in candidates:
        if c.is_file() and c not in seen:
            seen.add(c)
            result.append(c)
    return result
