def _coach_slash(profile: Path, chat_key: tuple[str, str], aircraft: str, session: str, tail: str) -> str:
    arg, now = tail.strip(), time.monotonic()
    if arg.lower() == "stop":
        with _lock:
            _coach_sessions.pop(chat_key, None)
        highlight.clear_highlight(profile, coach.COACH_HIGHLIGHT_ID)
        return "Coach session stopped and 3D highlight cleared."
    try:
        install_root = Path(runtime.find_install().path)
    except (DcsctlError, OSError):
        install_root = profile
    if arg.lower() in ("", "next", "check", "force"):
        with _lock:
            expired_own = _coach_sessions.get(chat_key) if (chat_key in _coach_sessions and _coach_sessions[chat_key][4] < now) else None
            for old in [k for k, v in _coach_sessions.items() if v[4] < now]:
                del _coach_sessions[old]
            entry = _coach_sessions.get(chat_key)
        if entry is None:
            if expired_own is not None and expired_own[2] == aircraft and expired_own[3] == session:
                highlight.clear_highlight(profile, coach.COACH_HIGHLIGHT_ID)
            return "No active coach session. Start one with /coach <workflow> (e.g. /coach cold_start)."
        state, wf, saved_ac, saved_sess, _exp = entry
        if saved_ac != aircraft or saved_sess != session:
            with _lock:
                _coach_sessions.pop(chat_key, None)
            highlight.clear_highlight(profile, coach.COACH_HIGHLIGHT_ID)
            return f"Coach session expired (was {saved_ac}/{saved_sess}, now {aircraft}/{session}). Restart with /coach <workflow>."
        telemetry = dict(flight_observation.snapshot(profile).get("fields", {}))
        bios_keys = [m.group(1) for chk in wf.steps[state.step_index].telemetry_checks if (m := re.match(r"^([A-Z][A-Z0-9_]+)", chk.strip()))]
        if bios_keys:
            try:
                raw = dcs_tools.observe(profile, bios_keys)
                if raw.get("session") in (None, "", session):
                    for k, v in (raw.get("observed") or raw.get("fields") or {}).items():
                        if isinstance(v, dict) and not v.get("unavailable") and v.get("state", "fresh") == "fresh" and v.get("value") is not None:
                            telemetry[k] = v["value"]
            except (DcsctlError, OSError, ValueError):
                pass
        nxt, msg = advance_coach_state(state, wf, telemetry, force=(arg.lower() == "force"))
        if nxt.completed:
            highlight.clear_highlight(profile, coach.COACH_HIGHLIGHT_ID)
            with _lock:
                _coach_sessions.pop(chat_key, None)
            return msg
        switches = highlight.load_aircraft_clickable(install_root, aircraft, profile)
        nxt = nxt.model_copy(update={"active_highlight": coach.highlight_for_step(profile, wf.steps[nxt.step_index], switches)})
        with _lock:
            _coach_sessions[chat_key] = (nxt, wf, aircraft, session, now + 3600)
        return msg
    wf = find_workflow_spec(arg, aircraft)
    if wf is None:
        return f"No workflow matching '{arg}' for {aircraft}. Use /workflow to list available procedures."
    state = CoachState(workflow_id=wf.workflow_id, aircraft_family=wf.aircraft_family, total_steps=len(wf.steps), active_highlight=coach.highlight_for_step(profile, wf.steps[0], highlight.load_aircraft_clickable(install_root, aircraft, profile)) if wf.steps else "")
    with _lock:
        for old in [k for k, v in _coach_sessions.items() if v[4] < now]:
            del _coach_sessions[old]
        if chat_key not in _coach_sessions and len(_coach_sessions) >= 100:
            del _coach_sessions[next(iter(_coach_sessions))]
        _coach_sessions[chat_key] = (state, wf, aircraft, session, now + 3600)
    return f"Coach started: {wf.title}. Step 1/{len(wf.steps)} ({wf.steps[0].phase}): {wf.steps[0].instruction}"
