def _f15c_tactical_workflows() -> tuple[WorkflowSpec, ...]:
    radar_lock = WorkflowSpec(
        workflow_id='radar_lock',
        aircraft_family='F-15C',
        title='F-15C Enemy Radar Lock & Engagement (BVR / ACM)',
        summary='Acquire hostile targets in BVR RWS/TWS (>10 nm) or instant WVR ACM Vertical Scan / Bore (<10 nm), lock, select weapon, and fire.',
        tags=('combat', 'lock', 'enemy', 'radar', 'bvr', 'acm', 'dogfight', 'target'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. BVR or Dogfight ACM Mode',
                instruction='For >10 nm select (2) Air-to-Air Beyond Visual Range Modes and Radar On/Off (plus Radar RWS/TWS Mode Select). For <10 nm select (3) Close Air Combat Vertical Scan Mode or (4) Close Air Combat Bore Mode.',
                control_queries=('(2) Air-to-Air Beyond Visual Range Modes', 'Radar On/Off', 'Radar RWS/TWS Mode Select', '(3) Close Air Combat Vertical Scan Mode', '(4) Close Air Combat Bore Mode'),
                telemetry_checks=('ias_mps', 'self.Heading')
            ),
            WorkflowStep(
                phase='2. Lock Target & Employ Weapon',
                instruction='Command Target Lock (or place ACM reticle on bandit for auto-lock), select missile/gun via Weapon Change or Cannon, verify HUD LA shoot cue, and press Weapon Fire.',
                control_queries=('Target Lock', 'Weapon Change', 'Cannon', 'Weapon Fire'),
                telemetry_checks=('self.Pitch', 'altitude_msl_m')
            )
        )
    )
    waypoint_flight = WorkflowSpec(
        workflow_id='waypoint_flight',
        aircraft_family='F-15C',
        title='F-15C Stepped Waypoint Navigation',
        summary='Intercept mission_targets route gates using small +/-0.01..0.03 roll pulses and stable 160-200 m/s cruise.',
        tags=('waypoint', 'navigation', 'route', 'steerpoint'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Turn to Mission Gate Bearing',
                instruction='Read mission_targets bearing_deg via flight_observe; use +/-0.01..0.03 roll pulses (0.5-1s steps) to bank 15-30 deg, neutralize roll, and roll out on bearing_deg.',
                control_queries=('Roll', 'Pitch', 'Throttle Both'),
                telemetry_checks=('self.Bank', 'self.Heading', 'altitude_msl_m')
            ),
            WorkflowStep(
                phase='2. Cruise & Gate Crossing',
                instruction='Advance in 5-10 sim-second steps holding 160-200 m/s IAS and target MSL band until distance_m < 1000 m.',
                control_queries=('Pitch', 'Throttle Both'),
                telemetry_checks=('ias_mps', 'altitude_msl_m', 'vertical_speed_mps')
            )
        )
    )
    return radar_lock, waypoint_flight
