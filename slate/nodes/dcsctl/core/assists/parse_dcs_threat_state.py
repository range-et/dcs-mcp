def parse_dcs_threat_state(status: dict[str, str]) -> ThreatState:
    nums: dict[str, float] = {}
    for k in ('flight.threat.bearing_deg', 'flight.threat.emitters', 'flight.snares.chaff', 'flight.snares.flare'):
        raw = status.get(k, '')
        if raw:
            with contextlib.suppress(ValueError):
                v = float(raw)
                if math.isfinite(v):
                    nums[k] = v
    bf: Literal['relative', 'compass'] = 'compass' if status.get('flight.threat.bearing_frame') == 'compass' else 'relative'
    return ThreatState(
        radar_lock=status.get('flight.threat.radar_lock') == 'true',
        missile_launch=status.get('flight.threat.missile_launch') == 'true',
        bearing_deg=nums.get('flight.threat.bearing_deg'),
        bearing_frame=bf,
        emitters=int(nums['flight.threat.emitters']) if 'flight.threat.emitters' in nums else 0,
        chaff_count=int(nums['flight.snares.chaff']) if 'flight.snares.chaff' in nums else None,
        flare_count=int(nums['flight.snares.flare']) if 'flight.snares.flare' in nums else None
    )
