def decide_auto_cms(
    context: FlightContext,
    threat: ThreatState,
    last_dispense_at: float,
    now: float,
    enabled: bool = True,
    profile: CombatBrainProfile | None = None,
    last_launch_at: float | None = None,
) -> AssistDecision:
    prof = profile if profile is not None else CombatBrainProfile()
    if not enabled or context.paused or context.multiplayer or not context.airborne or (context.altitude_agl_ft is not None and context.altitude_agl_ft < prof.min_airborne_agl_ft):
        return AssistDecision(action='none', reason='inactive')
    ev = advise_evasion(context, threat, prof.min_dive_agl_ft) if prof.evasion_callouts else ''
    launch_ref = last_dispense_at if last_launch_at is None else last_launch_at
    if threat.missile_launch or threat.ir_threat:
        if now - launch_ref < prof.launch_cooldown_s:
            return AssistDecision(action='none', reason='cooldown')
        head = f'Missile launch, {ev}' if ev else 'Missile launch!'
        return _launch_cms_decision(threat, head, prof)
    if not threat.radar_lock:
        return AssistDecision(action='none', reason='clear')
    if now - last_dispense_at < prof.lock_cooldown_s:
        return AssistDecision(action='none', reason='cooldown')
    prefix = 'Multiple spikes' if threat.emitters >= 2 else 'Spiked'
    head = f'{prefix}, {ev}' if ev else f'{prefix}!'
    if not prof.auto_dispense:
        return AssistDecision(action='none', callout=head, reason='advisory')
    chaff = threat.chaff_count
    if chaff == 0:
        return AssistDecision(action='none', callout=head, reason='winchester', bingo_alert='Winchester chaff!')
    return AssistDecision(action='chaff', callout=f'{head} Chaff out!', reason='radar_lock', bingo_alert='Low chaff!' if chaff is not None and chaff <= prof.bingo_floor else '')
