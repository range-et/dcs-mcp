def classify_flight_phase(
    context: FlightContext,
    threat: ThreatState,
    trend: TrendSummary | None = None,
    nearest_bandit_nm: float | None = None,
    tactical_summary: str = "",
) -> PhaseAssessment:
    if not context.aircraft and not context.session:
        return PhaseAssessment(phase='offline', summary='Flight phase: OFFLINE.', guidance=PHASE_HINTS['offline'])
    b_nm = nearest_bandit_nm
    if b_nm is None and tactical_summary:
        raw_tac = tactical_summary.rsplit(' | ', 1)[1] if (tactical_summary.startswith('Mission brief:') and ' | ' in tactical_summary) else ('' if tactical_summary.startswith('Mission brief:') else tactical_summary)
        air_part = raw_tac.split('SAM/Ground', 1)[0]
        m = _BANDIT_NM_RE.search(air_part)
        if m:
            b_nm = float(m.group(1))
    recent_t = trend is not None and trend.recent_threat_s is not None and trend.recent_threat_s <= 6.0
    under_threat = bool(threat.missile_launch or threat.ir_threat or threat.radar_lock or recent_t)
    carrier = bool(context.carrier_deck)
    cd_m = re.search(r'\bdist\s+(\d+)m\b', context.carrier_deck) if carrier else None
    on_carrier = carrier and (cd_m is None or int(cd_m.group(1)) <= 220)
    wvr = context.airborne and (threat.missile_launch or threat.ir_threat or (b_nm is not None and b_nm <= 12.0) or (threat.radar_lock and (b_nm is None or b_nm <= 15.0)))
    bvr = context.airborne and (not wvr) and (threat.radar_lock or (b_nm is not None and b_nm <= 60.0))
    agl = context.altitude_agl_ft
    ias = context.ias_kt
    vsi = context.vertical_speed_fpm
    rpm = context.rpm_pct
    phase: FlightPhase = 'cruise_nav'
    if not context.airborne:
        phase = 'carrier_deck' if on_carrier else ('cold_parking' if ((rpm is None or rpm < 25.0) and (ias is None or ias < 5.0)) else 'taxi_ground')
    elif wvr:
        phase = 'wvr_dogfight'
    elif bvr:
        phase = 'bvr_combat'
    elif agl is not None and agl < 2500.0 and ((vsi is not None and vsi >= 200.0) or (vsi is None and ((agl < 500.0 and ias is not None and ias >= 150.0) or (context.flaps_down is True and context.gear_down is not True)))):
        phase = 'takeoff_climb'
    elif context.gear_down is True or (agl is not None and agl < 2500.0 and ias is not None and ias < 210.0 and vsi is not None and vsi < -200.0) or (carrier and agl is not None and agl < 1500.0 and ias is not None and ias < 220.0):
        phase = 'approach_landing'
    guide = PHASE_HINTS[phase]
    if phase == 'carrier_deck' and ((rpm is not None and rpm < 90.0) or context.flaps_down is False):
        guide = 'Deck check BEFORE salute: set flaps HALF and run throttle to MIL/MAX AB.'
    tags = [phase.upper()]
    if under_threat:
        tags.append('UNDER THREAT')
    if b_nm is not None:
        tags.append(f'nearest bandit {b_nm:.1f} NM')
    return PhaseAssessment(phase=phase, under_threat=under_threat, carrier_present=carrier, bandit_wvr=wvr, bandit_bvr=bvr, summary=f'Flight phase: {", ".join(tags)}.', guidance=guide)
