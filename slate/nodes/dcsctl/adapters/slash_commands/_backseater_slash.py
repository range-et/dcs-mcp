def _backseater_slash(profile: Path, aircraft: str, head: str, tail: str, *, chat_key: tuple[str, str] = ("", ""), session: str = "", state: dict[str, Any] | None = None, store: ChatStore | None = None, chat: str = "", stop: threading.Event | None = None) -> str | None:
    if head == 'status' and state is not None:
        return json.dumps(state, ensure_ascii=False, indent=2)
    if head == 'telemetry':
        return json.dumps(dcs_tools.telemetry_fields(profile, tail), ensure_ascii=False, indent=2)
    if head == 'read':
        return json.dumps(dcs_tools.observe(profile, tail.split()), ensure_ascii=False, indent=2)
    if store is not None and stop is not None:
        res = _ops_slash(store, profile, chat, head, tail, stop)
        if res is not None:
            return res
    allow_hl = True if store is None else bool(store.settings().commands_enabled)
    mp = state is not None and state.get('multiplayer') == 'true'
    if head == 'coach':
        return _coach_slash(profile, chat_key, aircraft, session, tail, allow_highlight=(allow_hl and not mp), multiplayer=mp)
    if head in ('where', 'highlight'):
        if not tail:
            return 'Usage: /where <switch name> (e.g. /where battery switch)'
        return cockpit_ops.highlight_switch(profile, tail, aircraft, allow_send=allow_hl)
    if head == 'unhighlight':
        if not allow_hl:
            return 'Enable cockpit commands in Settings first.'
        if mp:
            return '3D cockpit highlight is unavailable in multiplayer.'
        highlight.clear_highlight(profile, 1)
        return 'Cleared 3D cockpit highlight.'
    if head in ('picture', 'divert'):
        en_sims = store.settings().enabled_sims if store is not None else ('dcs', 'bms', 'nuclear_option')
        return str(dcs_tools.tactical_brief(profile, head, enabled_sims=en_sims)['summary'])
    return None
