def detected_module(profile: str, enabled_sims: tuple[SimId, ...] = ('dcs',)) -> str:
    opt_label = sim_registry.detected_optional_sim_label(enabled_sims) if any(s != 'dcs' for s in enabled_sims) else ''
    if 'dcs' not in enabled_sims or not profile:
        return opt_label or ('Aircraft: automatic (configure a DCS profile)' if 'dcs' in enabled_sims else 'Aircraft: automatic (waiting for enabled simulator)')
    root = Path(profile)
    try:
        status_path = root / 'dcsctl/status.txt'
        if not status_path.is_file() or time.time() - status_path.stat().st_mtime > 3:
            return opt_label or 'Aircraft: automatic (waiting for fresh simulator status)'
        state = bridge_status(root)
        aircraft = state.get('aircraft', '')
        if not aircraft:
            return opt_label or 'Aircraft: automatic (waiting for a cockpit)'
        module = module_for(aircraft)
        return f"Aircraft: {aircraft} | Module: {module.name if module else 'unsupported'}"
    except (DcsctlError, OSError, ValueError):
        return opt_label or 'Aircraft: automatic (simulator status unavailable)'
