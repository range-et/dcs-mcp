def confirm_destructive(
    settings: ChatSettings,
    conversation_id: str,
    stop: threading.Event,
) -> str:
    if stop.is_set():
        raise InterruptedError('Command cancelled.')
    if not settings.commands_enabled:
        raise InvalidInputError('Enable cockpit commands in Settings first.')
    profile = Path(settings.dcs_dir)
    try:
        session = dcs_tools.identity(profile)['session']
    except DcsctlError:
        active = sim_registry.active_optional_sim(settings.enabled_sims)
        if active is None:
            raise
        session = active[1].session or f'{active[0].sim_id}-live'
    with _CONFIRM_LOCK:
        item = consume_confirmation(_PENDING_CONFIRMATIONS, conversation_id, session)
    if item is None:
        return 'No pending confirmation (none staged or expired).'
    if item.command_id.startswith('sim:'):
        return sim_registry.execute_sim_control(
            item.command_id, settings.enabled_sims,
            aircraft=item.aircraft, session=item.session,
            user_text='', allow_destructive=True
        )
    return dcs_tools.execute(
        settings, item.command_id, item.value,
        item.aircraft, item.session, stop, user_text=''
    )
