def _ops_tool(store: ChatStore, settings: Any, name: str, arguments: dict[str, Any], stop: threading.Event, chat_id: str = "assistant", user_text: str = "") -> tuple[str | None, dict[str, Any] | None]:
    if name not in _OPS_TOOL_NAMES:
        return (None, None)
    if _settings_stale(store, settings):
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    ut = user_text.strip()
    act = str(arguments.get('action', 'start')).strip().lower()
    cmode = str(arguments.get('coach_mode') or ('coach' if getattr(settings, 'teaching_mode', False) else 'auto')).strip().lower()
    qneg, rep = ('', 'none') if not ut else (is_question_or_negated_action(ut), evaluate_repeat_guard(ut)[0])
    mut = name in ('set_auto_cms', 'set_engine_assist', 'set_teaching_mode', 'set_power_mode', 'send_radio_menu', 'trigger_view', 'command_jester', 'spawn_aircraft', 'build_scenario') or (name == 'coach_procedure' and (act in ('next', 'skip', 'do_it') or (act == 'start' and cmode == 'auto')))
    allow_qneg = (qneg == 'question' and not mut and not (name == 'coach_procedure' and act == 'cancel')) or (qneg == 'negated' and name == 'coach_procedure' and act == 'cancel' and not re.search(r"\b(?:don['\u2019]?t|do\s+not|never|not|belay|disregard|negative)\b", ut, re.I))
    if qneg and not allow_qneg:
        raise ValueError('Do not execute cockpit ops on a question or negated request.')
    if mut and rep != 'none':
        raise ValueError('Use execute_command with an installed cockpit control for guarded weapon/destructive calls, never a cockpit-ops helper.')
    more, ddir = arguments.get('more_steps') is True or bool(re.search(r'\b(?:and|then)\b', user_text.lower())), str(getattr(settings, 'dcs_dir', '')).strip()
    if name in ('spawn_aircraft', 'build_scenario'):
        ac = arguments.get('aircraft')
        if not isinstance(ac, str) or not ac.strip():
            raise ValueError(f'{name} requires an aircraft string.')
        if name == 'build_scenario':
            return (None, _scenario_tool(settings, ac, arguments))
        if not settings.commands_enabled:
            raise ValueError('Enable cockpit commands in Settings first.')
        if not ddir:
            raise ValueError('DCS Saved Games folder is not configured.')
        raw_d = arguments.get('distance_nm', 5)
        try:
            dist_nm = float(raw_d) if not isinstance(raw_d, bool) else float('x')
        except (TypeError, ValueError) as exc:
            raise ValueError('spawn_aircraft requires a numeric distance_nm.') from exc
        return (tactical.spawn_aircraft(Path(ddir), ac, str(arguments.get('side', 'hostile')), dist_nm), {})
    if name == 'coach_procedure':
        out = flight_engineer.handle_checklist_tool(settings, arguments, stop)
    elif name in ('set_auto_cms', 'set_engine_assist', 'set_teaching_mode'):
        en = arguments.get('enabled')
        if not isinstance(en, bool):
            raise ValueError(f'{name} requires a boolean enabled flag.')
        fld, lbl = {'set_auto_cms': ('auto_countermeasures', 'Auto countermeasures'), 'set_engine_assist': ('auto_engine_management', 'Flight Engineer assist'), 'set_teaching_mode': ('teaching_mode', 'Teaching mode')}[name]
        store.save_settings(store.settings().model_copy(update={fld: en}))
        out = f'{lbl} enabled.' if en else f'{lbl} disabled.'
    elif name == 'highlight_switch':
        q = arguments.get('query')
        if not isinstance(q, str) or not q.strip():
            raise ValueError('highlight_switch requires a query string.')
        if not ddir and not any(s != 'dcs' for s in getattr(settings, 'enabled_sims', ('dcs',))):
            raise ValueError('DCS Saved Games folder is not configured.')
        out = cockpit_ops.highlight_switch(Path(ddir) if ddir else Path('.'), q, enabled_sims=getattr(settings, 'enabled_sims', ('dcs',)), allow_send=bool(getattr(settings, 'commands_enabled', False)))
    else:
        k, fn = {'set_power_mode': ('mode', flight_engineer.execute_power_mode), 'send_radio_menu': ('steps', cockpit_ops.send_radio), 'trigger_view': ('name', cockpit_ops.send_view), 'command_jester': ('action', cockpit_ops.send_jester)}[name]
        v = arguments.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f'{name} requires a {k} string.')
        out = fn(settings, v, stop)
    return (None, {'executed': out}) if more else (out, {})
