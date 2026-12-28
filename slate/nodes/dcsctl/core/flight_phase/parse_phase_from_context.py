def parse_phase_from_context(live_ctx: str) -> tuple[FlightPhase, bool]:
    phase_map: dict[str, FlightPhase] = {
        'offline': 'offline',
        'cold_parking': 'cold_parking',
        'taxi_ground': 'taxi_ground',
        'carrier_deck': 'carrier_deck',
        'takeoff_climb': 'takeoff_climb',
        'cruise_nav': 'cruise_nav',
        'bvr_combat': 'bvr_combat',
        'wvr_dogfight': 'wvr_dogfight',
        'aar_refuel': 'aar_refuel',
        'approach_landing': 'approach_landing'
    }
    pm = re.search(r'Flight phase:\s*([A-Z_]+)', live_ctx)
    if pm:
        phase = phase_map.get(pm.group(1).lower(), 'offline')
    elif live_ctx.startswith('Flight state: AIRBORNE'):
        phase = 'cruise_nav'
    elif live_ctx.startswith('Flight state: ON GROUND'):
        phase = 'taxi_ground'
    else:
        phase = 'offline'
    under_threat = ('UNDER THREAT' in live_ctx) or ('MISSILE LAUNCH' in live_ctx) or ('RADAR LOCK' in live_ctx)
    return phase, under_threat
