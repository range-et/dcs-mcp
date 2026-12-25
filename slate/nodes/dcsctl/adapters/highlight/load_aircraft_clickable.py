def load_aircraft_clickable(install_dir: Path, aircraft: str, saved_games_dir: Path | None = None) -> tuple[ClickableSwitch, ...]:
    mod = CLICKABLE_MOD_DIRS.get(aircraft)
    if not mod:
        return ()
    roots = [install_dir] + ([saved_games_dir] if saved_games_dir is not None else [])
    candidates = [
        root / 'Mods' / 'aircraft' / mod / 'Cockpit' / sub
        for root in roots
        for sub in ('Scripts/clickabledata.lua', 'clickabledata.lua')
    ]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        return ()
    raw = path.read_bytes()[:MAX_CLICKABLE_BYTES].decode('utf-8', errors='replace')
    return parse_clickabledata(raw)
