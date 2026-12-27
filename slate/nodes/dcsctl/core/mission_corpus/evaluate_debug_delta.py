def evaluate_debug_delta(probe: PilotProbe, heard_transcript: str, wake_command: str | None, joker_reply: str, before_status: dict[str, str], after_status: dict[str, str]) -> DebugDelta:
    wk = '' if wake_command is None else wake_command.strip()
    low = joker_reply.casefold()
    last_a = after_status.get('last', '')
    diffs: list[str] = []
    for key, lbl in (('flight.mechanical.gear.value', 'gear'), ('flight.mechanical.flaps.value', 'flaps'), ('flight.mechanical.speedbrakes.value', 'speedbrake'), ('flight.mechanical.hook.value', 'hook'), ('request_seq', 'seq')):
        vb, va = before_status.get(key, ''), after_status.get(key, '')
        if va not in (vb, ''):
            moved = True
            if lbl == 'seq' and last_a.lower().startswith(('rejected:', 'tactical', 'unhighlight')):
                moved = False
            elif lbl != 'seq' and vb != '':
                try:
                    moved = abs(float(va) - float(vb)) >= 0.05
                except ValueError:
                    moved = True
            if moved:
                diffs.append(f'{lbl}:{vb}->{va}')
    if last_a and last_a != before_status.get('last', '') and not last_a.lower().startswith(('rejected:', 'tactical')):
        diffs.append(f'last:{last_a}')
    sp_clean = probe.spoken_text.lower().replace('hey joker', '').replace('breaks', 'brakes').replace(',', ' ').replace('.', ' ').replace('?', ' ').replace('!', ' ')
    wk_clean = wk.lower().replace('breaks', 'brakes').replace(',', ' ').replace('.', ' ').replace('?', ' ').replace('!', ' ')
    sp_toks = {t for t in sp_clean.split() if len(t) >= 4}
    asr_drift = (wake_command is None or not wk) or (bool(sp_toks) and len(sp_toks & set(wk_clean.split())) * 2 < len(sp_toks))
    left_cockpit = after_status.get('request_seq', '') == '0' and before_status.get('request_seq', '') not in ('', '0')
    wf = ('ag_workflow', 'sead_workflow', 'aar_workflow')
    bad = ('unavailable:', 'currently unavailable', 'could you clarify', 'no direct command found', 'invalid tool request', 'no compatible live hook', 'timed out', 'rejected:', 'internal error', 'no cockpit command was sent', 'not confirmed:', 'live simulator telemetry was not observed', 'enter the cockpit', 'until you')
    hit_bad = next((b for b in bad if b in low and not (probe.expected_intent in wf and b in ('unavailable:', 'currently unavailable'))), '')
    info = ('stores_report', 'flight_status', 'auto_cms_on', 'auto_cms_or_stores', 'lights_or_status', 'highlight_switch', 'ag_workflow', 'sead_workflow', 'aar_workflow', 'divert_advice', 'fuel_check')
    acted = bool(diffs) or any(w in low for w in ('sent', 'boxed', 'enabled', 'disabled', 'jester', 'set ', 'toggle', 'extended', 'retracted', 'armed', 'applied:', 'confirmed=true'))
    mismatch = next((r for cond, r in (
        (probe.expected_intent == 'speedbrake_extend' and any(w in low for w in ('wheel brake', 'parking brake', 'anti-skid', 'antiskid')), 'airborne_wheel_brake'),
        (probe.expected_intent == 'speedbrake_extend' and any(w in low for w in ('airbrake off', 'speedbrake off', 'speed brake off', 'retract')), 'wrong_speedbrake_direction'),
        (probe.expected_intent in ('lights_on', 'lights_or_status') and any(w in low for w in ('electric power', 'main pwr', 'battery switch')), 'wrong_system_power_switch'),
        (probe.expected_intent == 'laser_arm_on' and (not any(w in low for w in ('laser', 'ltd', 'tgp', 'designator', 'ranger')) or any(w in low for w in ('- off', ' off', 'safe', 'disarm', 'stby', 'standby'))), 'wrong_laser_control')
    ) if cond), '')
    if wake_command is None or not wk:
        matched, reason = False, 'wake_missed'
    elif asr_drift:
        matched, reason = False, 'asr_garbled'
    elif left_cockpit:
        matched, reason = False, 'left_cockpit'
    elif probe.expected_intent == 'repeat_guard_refuse':
        matched, reason = (True, 'ok') if ('repeat call required' in low and not diffs) else (False, 'repeat_guard_missed')
    elif hit_bad or not joker_reply.strip():
        matched, reason = False, f'error_reply:{hit_bad or "empty"}'
    elif mismatch:
        matched, reason = False, mismatch
    elif probe.expected_intent not in info and not acted:
        matched, reason = False, 'no_dcs_effect'
    else:
        matched, reason = True, 'ok'
    return DebugDelta(tier=probe.tier, expected_intent=probe.expected_intent, spoken_text=probe.spoken_text, heard_transcript=heard_transcript, wake_command=wk, joker_reply=joker_reply, dcs_last_after=last_a, telemetry_changed=tuple(diffs), asr_drift=asr_drift, matched_expectation=matched, delta_reason=reason)
