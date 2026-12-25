def _installed_aircraft(profile: Path, install_root: Path | None = None) -> frozenset[str] | None:
    if install_root is None:
        try:
            install_root = Path(dcs_runtime.find_install().path)
        except (DcsctlError, OSError):
            return None
    found_dirs: set[str] = set()
    for root in (profile, install_root):
        mods = root / 'Mods' / 'aircraft'
        if mods.is_dir():
            found_dirs.update(p.name.lower() for p in mods.iterdir() if p.is_dir())
    return frozenset(ac for ac, dirs in AIRCRAFT_MOD_DIRS.items() if any(d in found_dirs for d in dirs))
