def auto_box_control(profile: Path, aircraft: str, label: str, *, highlight_id: int = 1) -> str:
    low = label.strip().lower()
    if not low or aircraft not in CLICKABLE_MOD_DIRS or any(k in low for k in _HOTAS_SKIP):
        return ''
    try:
        state = runtime.bridge_status(profile)
        if state.get('phase') != 'simulation' or state.get('multiplayer') == 'true' or not state.get('real_time'):
            return ''
        install_dir = Path(runtime.find_install().path)
        key = (str(install_dir), str(profile.resolve()), aircraft)
        with _CLICKABLE_LOCK:
            switches = _CLICKABLE_CACHE.get(key)
        if switches is None:
            switches = load_aircraft_clickable(install_dir, aircraft, profile)
            if switches:
                with _CLICKABLE_LOCK:
                    _CLICKABLE_CACHE[key] = switches
        matches = find_clickable_switch(switches, label, limit=1)
        if not matches:
            return ''
        send_highlight(profile, highlight_id, matches[0].element_name)
        return matches[0].element_name
    except (DcsctlError, OSError):
        return ''
