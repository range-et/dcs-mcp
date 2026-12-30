def actuate_gazed_switch(
    settings: ChatSettings,
    value: float | None,
    stop: threading.Event,
) -> str:
    if stop.is_set():
        raise InterruptedError('Command cancelled.')
    if not settings.commands_enabled:
        raise InvalidInputError('Enable cockpit commands in Settings first.')
    ddir = str(getattr(settings, 'dcs_dir', '')).strip()
    if not ddir:
        raise InvalidInputError('DCS Saved Games folder is not configured.')
    eng = world_state.get_world_engine()
    gazed = eng.get_gazed_switch() if hasattr(eng, 'get_gazed_switch') else None
    if gazed is None:
        snap = eng.latest()
        gazed = getattr(snap, 'gazed_switch', None) if snap is not None else None
    if gazed is None:
        return 'No cockpit switch is currently under your helmet gaze. Look directly at a switch and try again.'
    hint = str(getattr(gazed, 'hint', '') or '').strip()
    if not hint:
        return 'No labeled cockpit switch is currently under your helmet gaze.'
    if is_destructive_request('', hint):
        return f'{hint} is a guarded destructive control; use the explicit repeat call instead of gaze actuation.'
    profile = Path(ddir)
    state = dcs_tools.identity(profile)
    ac, sess = state['aircraft'], state['session']
    found = dcs_tools.list_commands(profile, hint)
    cmds = [c for c in found.get('commands', []) if not c.get('unavailable')]
    if not cmds:
        return f'Looking at {hint}, but no executable cockpit command matched it in {ac}.'
    cid = str(cmds[0]['id'])
    val = int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    res = dcs_tools.execute(settings, cid, val, ac, sess, stop)
    return f'Gazed switch ({hint}): {res}'
