def _ops_tool(store: ChatStore, settings: Any, name: str, arguments: dict[str, Any], stop: threading.Event, chat_id: str = "assistant", user_text: str = "") -> tuple[str | None, dict[str, Any] | None]:
    _ = (chat_id, user_text)
    if name not in _OPS_TOOL_NAMES:
        return (None, None)
    if _settings_stale(store, settings):
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    more, ddir = arguments.get('more_steps') is True, str(getattr(settings, 'dcs_dir', '')).strip()
    if name in ('spawn_aircraft', 'build_scenario'):
        ac = arguments.get('aircraft')
        if not isinstance(ac, str) or not ac.strip():
            raise ValueError(f'{name} requires an aircraft string.')
        if name == 'build_scenario':
            return (None, _scenario_tool(settings, ac, arguments))
        if not settings.commands_enabled or not ddir:
            raise ValueError('Enable cockpit commands in Settings first.' if not settings.commands_enabled else 'DCS Saved Games folder is not configured.')
        raw_d = arguments.get('distance_nm', 5)
        try:
            dist_nm = float(raw_d) if not isinstance(raw_d, bool) else float('x')
        except (TypeError, ValueError) as exc:
            raise ValueError('spawn_aircraft requires a numeric distance_nm.') from exc
        return (tactical.spawn_aircraft(Path(ddir), ac, str(arguments.get('side', 'hostile')), dist_nm), {})
    if name in ('coach_procedure', 'acquire_target', 'cycle_target', 'drop_lock'):
        out = flight_engineer.handle_checklist_tool(settings, arguments, stop) if name == 'coach_procedure' else flight_engineer.handle_radar_tool(settings, name, arguments, stop)
    elif name in ('set_auto_cms', 'set_engine_assist', 'set_teaching_mode'):
        en = arguments.get('enabled')
        if not isinstance(en, bool):
            raise ValueError(f'{name} requires a boolean enabled flag.')
        fld, lbl = {'set_auto_cms': ('auto_countermeasures', 'Auto countermeasures'), 'set_engine_assist': ('auto_engine_management', 'Flight Engineer assist'), 'set_teaching_mode': ('teaching_mode', 'Teaching mode')}[name]
        store.save_settings(store.settings().model_copy(update={fld: en}))
        out = f'{lbl} enabled.' if en else f'{lbl} disabled.'
    elif name == 'actuate_gazed_switch':
        out = cockpit_ops.actuate_gazed_switch(settings, float(arguments['value']) if isinstance(arguments.get('value'), (int, float)) and not isinstance(arguments.get('value'), bool) else None, stop)
    elif name == 'highlight_switch':
        q = arguments.get('query')
        if not isinstance(q, str) or not q.strip():
            raise ValueError('highlight_switch requires a query string.')
        if not ddir and not any(s != 'dcs' for s in getattr(settings, 'enabled_sims', ('dcs',))):
            raise ValueError('DCS Saved Games folder is not configured.')
        out = cockpit_ops.highlight_switch(Path(ddir) if ddir else Path('.'), q, enabled_sims=getattr(settings, 'enabled_sims', ('dcs',)), allow_send=bool(getattr(settings, 'commands_enabled', False)))
    elif name == 'send_radio_menu':
        v = arguments.get('steps')
        if not isinstance(v, str) or not v.strip():
            raise ValueError('send_radio_menu requires a steps string.')
        raw_st, raw_rd, rf = arguments.get("station"), arguments.get("radio"), arguments.get("frequency_mhz")
        st = raw_st if isinstance(raw_st, str) else ""
        rd = raw_rd if isinstance(raw_rd, str) else ""
        fm = float(rf) if isinstance(rf, (int, float)) and not isinstance(rf, bool) else None
        out = cockpit_ops.send_radio(settings, v, stop, station=st, frequency_mhz=fm, radio=rd) if (st or rd or fm is not None) else cockpit_ops.send_radio(settings, v, stop)
    else:
        k, fn = {'set_power_mode': ('mode', flight_engineer.execute_power_mode), 'trigger_view': ('name', cockpit_ops.send_view), 'command_jester': ('action', cockpit_ops.send_jester)}[name]
        v = arguments.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f'{name} requires a {k} string.')
        out = fn(settings, v, stop)
    return (None, {'executed': out}) if more else (out, {})
