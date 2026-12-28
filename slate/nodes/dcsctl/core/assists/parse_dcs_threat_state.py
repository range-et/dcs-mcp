def parse_dcs_threat_state(status: dict[str, str]) -> ThreatState:
    nums = _parse_finite_floats(status, ('flight.threat.bearing_deg', 'flight.threat.emitters', 'flight.snares.chaff', 'flight.snares.flare'))
    bf: Literal['relative', 'compass'] = 'compass' if status.get('flight.threat.bearing_frame') == 'compass' else 'relative'
    mtype = status.get('flight.threat.missile_type', '').lower().replace('-', '_')
    is_ir = bool(mtype) and any(tok in mtype for tok in IR_MISSILE_TOKENS)
    launch = status.get('flight.threat.missile_launch') == 'true'
    rlock = status.get('flight.threat.radar_lock') == 'true' or (launch and bool(mtype) and not is_ir)
    return ThreatState(
        radar_lock=rlock,
        missile_launch=launch,
        ir_threat=is_ir,
        bearing_deg=nums.get('flight.threat.bearing_deg'),
        bearing_frame=bf,
        emitters=int(nums['flight.threat.emitters']) if 'flight.threat.emitters' in nums else 0,
        chaff_count=int(nums['flight.snares.chaff']) if 'flight.snares.chaff' in nums else None,
        flare_count=int(nums['flight.snares.flare']) if 'flight.snares.flare' in nums else None
    )
