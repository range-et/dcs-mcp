def _resolve_live_context(
    settings: Any, text: str
) -> tuple[dict[str, Any] | None, str, bool, Path]:
    found: Any = None
    live_ctx = ''
    dcs_dir = str(getattr(settings, 'dcs_dir', '')).strip()
    enabled: Any = getattr(settings, 'enabled_sims', ('dcs',))
    profile = Path(dcs_dir) if dcs_dir else Path('.')
    if dcs_dir and 'dcs' in enabled:
        try:
            live_ctx = cockpit_ops.live_flight_context(profile)
        except (DcsctlError, OSError, ValueError):
            live_ctx = ''
        try:
            found = dcs_tools.list_commands(profile, text)
        except (DcsctlError, OSError, ValueError, KeyError):
            found = None
    if found is None or str(found.get('session', '')) in ('', 'offline'):
        allow_g = not getattr(settings, 'confirm_destructive', True)
        opt = sim_registry.list_active_sim_controls(enabled, text, CONTEXT_CANDIDATES, allow_destructive=allow_g)
        if opt is not None:
            found = opt
            live_ctx = str(opt.get('live_ctx', ''))
    return found, live_ctx, False, profile
