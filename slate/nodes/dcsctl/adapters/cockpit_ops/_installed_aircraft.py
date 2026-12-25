def _installed_aircraft(profile: Path, install_root: Path | None = None) -> frozenset[str]:
    roots: list[Path] = [profile]
    if install_root is not None:
        roots.append(install_root)
    else:
        with contextlib.suppress(DcsctlError, OSError):
            roots.append(Path(dcs_runtime.find_install().path))
    found_dirs: set[str] = set()
    for root in roots:
        mods = root / 'Mods' / 'aircraft'
        if mods.is_dir():
            found_dirs.update(p.name.lower() for p in mods.iterdir() if p.is_dir())
    return frozenset(ac for ac, dirs in AIRCRAFT_MOD_DIRS.items() if any(d in found_dirs for d in dirs))
