def _resolve_live_context(
    settings: Any, text: str
) -> tuple[dict[str, Any] | None, str, bool, Path]:
    found: Any = None
    live_ctx = ''
    low_q = text.lower()
    dcs_dir = str(getattr(settings, 'dcs_dir', '')).strip()
    enabled: Any = getattr(settings, 'enabled_sims', ('dcs',))
    air_brk = False
    profile = Path(dcs_dir) if dcs_dir else Path('.')
    brk_words = any(w in low_q for w in ('brake', 'breaks', 'board', 'boards', 'slow me down')) and not any(w in low_q for w in ('wheel', 'park', 'lock'))
    if dcs_dir and 'dcs' in enabled:
        try:
            live_ctx = cockpit_ops.live_flight_context(profile)
        except (DcsctlError, OSError, ValueError):
            live_ctx = ''
        air_brk = live_ctx.startswith('Flight state: AIRBORNE') and brk_words
        query = 'speed brake' if air_brk else text
        try:
            found = dcs_tools.list_commands(profile, query)
        except (DcsctlError, OSError, ValueError, KeyError):
            found = None
    else:
        query = text
    if found is None or str(found.get('session', '')) in ('', 'offline'):
        allow_g = (not getattr(settings, 'confirm_destructive', True)) or (evaluate_repeat_guard(text)[0] == 'satisfied')
        opt = sim_registry.list_active_sim_controls(enabled, query, CONTEXT_CANDIDATES, allow_destructive=allow_g)
        if opt is not None:
            found = opt
            live_ctx = str(opt.get('live_ctx', ''))
            air_brk = live_ctx.startswith('Flight state: AIRBORNE') and brk_words
    return found, live_ctx, air_brk, profile
