def _coach_slash(profile: Path, chat_key: tuple[str, str], aircraft: str, session: str, tail: str, *, allow_highlight: bool = True, multiplayer: bool = False) -> str:
    def _clear(st: Any = None) -> bool:
        if allow_highlight or (bool(getattr(st, 'active_highlight', '')) and not multiplayer):
            highlight.clear_highlight(profile, coach.COACH_HIGHLIGHT_ID)
            return True
        return False
    arg, now = tail.strip(), time.monotonic()
    if arg.lower() == 'stop':
        with _lock:
            prev = _coach_sessions.get(chat_key)
        cleared = _clear(prev[0] if prev is not None else None)
        with _lock:
            _coach_sessions.pop(chat_key, None)
        return 'Coach session stopped and 3D highlight cleared.' if cleared else 'Coach session stopped.'
    try:
        install_root = Path(runtime.find_install().path)
    except (DcsctlError, OSError):
        install_root = profile
    def _hl(step: WorkflowStep) -> str:
        return coach.highlight_for_step(profile, step, highlight.load_aircraft_clickable(install_root, aircraft, profile)) if allow_highlight else ''
    if arg.lower() in ('', 'next', 'check', 'force'):
        with _lock:
            expired_own = _coach_sessions.get(chat_key) if (chat_key in _coach_sessions and _coach_sessions[chat_key][4] < now) else None
            for old in [k for k, v in _coach_sessions.items() if v[4] < now]:
                del _coach_sessions[old]
            entry = _coach_sessions.get(chat_key)
        if entry is None:
            if expired_own is not None and expired_own[2] == aircraft and expired_own[3] == session:
                _clear(expired_own[0])
            return 'No active coach session. Start one with /coach <workflow> (e.g. /coach cold_start).'
        state, wf, saved_ac, saved_sess, _exp = entry
        if saved_ac != aircraft or saved_sess != session:
            _clear(state)
            with _lock:
                _coach_sessions.pop(chat_key, None)
            return f'Coach session expired (was {saved_ac}/{saved_sess}, now {aircraft}/{session}). Restart with /coach <workflow>.'
        nxt, msg = advance_coach_state(state, wf, _coach_telemetry(profile, session, wf.steps[state.step_index]), force=(arg.lower() == 'force'))
        if nxt.completed:
            _clear(state)
            with _lock:
                _coach_sessions.pop(chat_key, None)
            return msg
        nxt = nxt.model_copy(update={'active_highlight': _hl(wf.steps[nxt.step_index])})
        with _lock:
            _coach_sessions[chat_key] = (nxt, wf, aircraft, session, now + 3600)
        return msg
    wf = find_workflow_spec(arg, aircraft)
    if wf is None:
        return f"No workflow matching '{arg}' for {aircraft}. Use /workflow to list available procedures."
    state = CoachState(workflow_id=wf.workflow_id, aircraft_family=wf.aircraft_family, total_steps=len(wf.steps), active_highlight=_hl(wf.steps[0]) if wf.steps else '')
    with _lock:
        for old in [k for k, v in _coach_sessions.items() if v[4] < now]:
            del _coach_sessions[old]
        if chat_key not in _coach_sessions and len(_coach_sessions) >= 100:
            del _coach_sessions[next(iter(_coach_sessions))]
        _coach_sessions[chat_key] = (state, wf, aircraft, session, now + 3600)
    return f'Coach started: {wf.title}. Step 1/{len(wf.steps)} ({wf.steps[0].phase}): {wf.steps[0].instruction}'
