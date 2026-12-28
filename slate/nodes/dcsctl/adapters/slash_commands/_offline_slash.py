def _offline_slash(store: ChatStore, profile: Path, chat: str, text: str, stop: threading.Event) -> str | None:
    low = text.lower()
    if low == '/assist' or low.startswith('/assist '):
        arg = low[7:].strip()
        s = store.settings()
        if arg in ('cms on', 'on'):
            store.save_settings(s.model_copy(update={'auto_countermeasures': True}))
            return 'Auto countermeasures enabled.'
        if arg in ('cms off', 'off'):
            store.save_settings(s.model_copy(update={'auto_countermeasures': False}))
            return 'Auto countermeasures disabled.'
        if arg == 'engine on':
            store.save_settings(s.model_copy(update={'auto_engine_management': True}))
            return 'Flight Engineer assist enabled.'
        if arg == 'engine off':
            store.save_settings(s.model_copy(update={'auto_engine_management': False}))
            return 'Flight Engineer assist disabled.'
        return f"Assists: auto_countermeasures={'ON' if s.auto_countermeasures else 'OFF'}, auto_engine_management={'ON' if s.auto_engine_management else 'OFF'}. Use /assist cms|engine on|off."
    if low == '/power' or low.startswith('/power '):
        arg = text.partition(' ')[2].strip()
        if not arg:
            return 'Usage: /power <combat|climb|cruise|max continuous|radiators auto|approach|idle>'
        return flight_engineer.execute_power_mode(store.settings(), arg, stop)
    if low in ('/picture', '/divert'):
        return str(dcs_tools.tactical_brief(profile, low[1:], enabled_sims=store.settings().enabled_sims)['summary'])
    if low == '/spend':
        return trace_store.format_spend_report(store)
    if low == '/debrief':
        return trace_store.debrief_report(store, chat)
    if low == '/feedback' or low.startswith('/feedback '):
        return trace_store.record_feedback(store, chat, text[9:].strip())
    if low == '/trackir' or low.startswith('/trackir '):
        return _trackir_reply(profile, text[8:].strip())
    if text.startswith('/mission ') or text == '/flight':
        return _mission_reply(store, text, stop)
    if text == '/bindings' or text.startswith('/bindings '):
        return _bindings_reply(profile, text[9:].strip())
    if low in ('/workflow', '/workflows') or low.startswith(('/workflow ', '/workflows ')):
        return _workflow_reply(profile, text.partition(' ')[2].strip())
    if low == '/scenario' or low.startswith('/scenario '):
        return _ops_slash(store, profile, chat, 'scenario', text.partition(' ')[2].strip(), stop)
    return None
