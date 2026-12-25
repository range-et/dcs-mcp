def _f22a_workflows() -> tuple[WorkflowSpec, ...]:
    cold_start = WorkflowSpec(
        workflow_id='cold_start',
        title='F-22A Raptor Cold Start',
        summary='Battery ON, APU start, Left/Right F119 engines start to idle, avionics/MFDs ON, and close Canopy.',
        tags=('startup', 'cold', 'engine', 'apu', 'raptor', 'f22'),
        aircraft_family='F-22A',
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Battery, APU & Engine Start',
                instruction='Switch Battery ON, engage APU Start, then start Left and Right engines (Engines Start) and verify RPM stabilizes at idle.',
                control_queries=('Battery', 'APU', 'Engines Start', 'Throttle'),
                telemetry_checks=('engine.RPM.left > 55', 'engine.RPM.right > 55')
            ),
            WorkflowStep(
                phase='2. Canopy & Avionics',
                instruction='Close Canopy, confirm HUD/MFDs active, and check exterior navigation lights before taxi.',
                control_queries=('Canopy', 'Navigation lights'),
                telemetry_checks=('mechanical.canopy.value',)
            ),
        )
    )
    takeoff = WorkflowSpec(
        workflow_id='takeoff',
        title='F-22A Raptor Takeoff',
        summary='Verify canopy locked, advance throttles to MIL/AB, rotate ~140-150 kt, and retract Landing Gear Up on positive climb.',
        tags=('takeoff', 'departure', 'launch', 'raptor', 'f22'),
        aircraft_family='F-22A',
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Roll, Rotate & Gear Up',
                instruction='Confirm Canopy closed, advance Throttle Both to MIL or AB, rotate smoothly at ~145 kt to 10 deg pitch, and command Landing Gear Up on positive climb.',
                control_queries=('Throttle Both', 'Landing Gear Up', 'Canopy'),
                telemetry_checks=('ias_mps > 72', 'vertical_speed_mps > 2', 'mechanical.gear.value < 0.1')
            ),
        )
    )
    landing = WorkflowSpec(
        workflow_id='landing',
        title='F-22A Raptor Approach & Landing',
        summary='Decelerate below 250 kt with Airbrake, lower Landing Gear Down, fly ~135-145 kt approach, flare and aerobrake.',
        tags=('landing', 'approach', 'recovery', 'raptor', 'f22'),
        aircraft_family='F-22A',
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Airbrake, Gear Down & Touchdown',
                instruction='Use Airbrake On to slow below 250 kt, command Landing Gear Down, fly stable ~140 kt final, flare gently to idle, aerobrake, then apply wheel brakes.',
                control_queries=('Airbrake On', 'Landing Gear Down', 'Wheel Brake'),
                telemetry_checks=('ias_mps < 130', 'mechanical.gear.value > 0.9')
            ),
        )
    )
    return cold_start, takeoff, landing
