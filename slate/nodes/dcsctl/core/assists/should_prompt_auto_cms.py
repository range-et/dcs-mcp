def should_prompt_auto_cms(
    context: FlightContext,
    threat: ThreatState,
    auto_cms_enabled: bool,
    last_prompt_at: float,
    now: float,
    cooldown_s: float = 45.0,
    combat_mode_active: bool = False,
) -> str:
    if auto_cms_enabled or context.paused or context.multiplayer or not context.airborne:
        return ''
    if now - last_prompt_at < cooldown_s:
        return ''
    if threat.chaff_count == 0 and threat.flare_count == 0:
        return ''
    if threat.missile_launch or threat.ir_threat:
        return 'Missile launch — Auto-CMS is off. Want me to enable Auto-CMS?'
    if threat.radar_lock:
        return 'Spiked — Auto-CMS is off. Want me to enable Auto-CMS?'
    if combat_mode_active:
        return 'Combat mode active — want me to enable Auto-CMS?'
    return ''
