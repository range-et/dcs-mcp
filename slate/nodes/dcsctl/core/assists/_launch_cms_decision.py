def _launch_cms_decision(
    threat: ThreatState,
    head: str,
    prof: CombatBrainProfile,
) -> AssistDecision:
    chaff = threat.chaff_count
    flare = threat.flare_count
    if not prof.auto_dispense:
        return AssistDecision(action='none', callout=head, reason='advisory')
    if threat.ir_threat and not threat.radar_lock:
        if flare == 0:
            return AssistDecision(action='none', callout=head, reason='winchester', bingo_alert='Winchester flares!')
        return AssistDecision(action='flare', callout=f'{head} Flares out!', reason='ir_threat',
                              bingo_alert='Low flares!' if flare is not None and flare <= prof.bingo_floor else '')
    if chaff == 0 and flare == 0:
        return AssistDecision(action='none', callout=head, reason='winchester', bingo_alert='Winchester countermeasures!')
    action: CmsActionKind = 'flare' if chaff == 0 else ('chaff' if flare == 0 else 'both')
    low = (chaff is not None and chaff <= prof.bingo_floor) or (flare is not None and flare <= prof.bingo_floor)
    return AssistDecision(action=action, callout=f'{head} Countermeasures out!', reason='missile_launch',
                          bingo_alert='Low countermeasures!' if low else '')
