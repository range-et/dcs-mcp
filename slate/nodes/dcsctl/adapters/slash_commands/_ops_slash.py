def _ops_slash(
    store: ChatStore,
    profile: Path,
    chat: str,
    head: str,
    tail: str,
    stop: threading.Event,
) -> str | None:
    if head == 'radio':
        if not tail:
            return 'Usage: /radio <steps or preset> (e.g. /radio atc,1,1 or /radio open,f10,f2)'
        return cockpit_ops.send_radio(store.settings(), tail, stop)
    if head == 'view':
        if not tail:
            return 'Usage: /view <cockpit|external|flyby|chase|map|kneeboard|active_pause|...>'
        return cockpit_ops.send_view(store.settings(), tail, stop)
    if head == 'jester':
        if not tail:
            return 'Usage: /jester <break_lock|tid_100|wcs_tws|silent|talk|iceman_hold|...>'
        return cockpit_ops.send_jester(store.settings(), tail, stop)
    if head == 'awacs':
        mode = tail.split(maxsplit=1)[0] if tail.strip() else 'bogey_dope'
        return str(cockpit_ops.awacs_call(profile, mode)['summary'])
    if head == 'confirm':
        return cockpit_ops.confirm_destructive(store.settings(), chat, stop)
    if head == 'scenario':
        return _scenario_slash(profile, tail)
    return None
