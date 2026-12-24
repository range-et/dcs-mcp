def load_aircraft_clickable(install_dir: Path, aircraft: str) -> tuple[ClickableSwitch, ...]:
    mod = CLICKABLE_MOD_DIRS.get(aircraft)
    if not mod:
        return ()
    cockpit = install_dir / "Mods" / "aircraft" / mod / "Cockpit"
    candidates = (cockpit / "Scripts" / "clickabledata.lua", cockpit / "clickabledata.lua")
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        return ()
    raw = path.read_bytes()[:MAX_CLICKABLE_BYTES].decode("utf-8", errors="replace")
    return parse_clickabledata(raw)
