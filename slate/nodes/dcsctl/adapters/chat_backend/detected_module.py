def detected_module(profile: str) -> str:
    """Read-only UI detection; never refresh a catalogue or send a bridge command."""
    if not profile:
        return "Aircraft: automatic (configure a DCS profile)"
    root = Path(profile)
    try:
        status_path = root / "dcsctl/status.txt"
        if not status_path.is_file() or time.time() - status_path.stat().st_mtime > 3:
            return "Aircraft: automatic (waiting for fresh simulator status)"
        state = bridge_status(root)
        aircraft = state.get("aircraft", "")
        if not aircraft:
            return "Aircraft: automatic (waiting for a cockpit)"
        module = module_for(aircraft)
        return f"Aircraft: {aircraft} | Module: {module.name if module else 'unsupported'}"
    except (DcsctlError, OSError, ValueError):
        return "Aircraft: automatic (simulator status unavailable)"
