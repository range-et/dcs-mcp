def _f14b_start_launch() -> tuple[WorkflowSpec, ...]:
    cold_start = WorkflowSpec(
        workflow_id='cold_start',
        aircraft_family='F-14B',
        title='F-14B NATOPS Cold Start (Pilot + Jester)',
        summary='Parking brake & oxygen ON, right-then-left engine crank to 62-78% idle RPM, SAS switches ON, and Master Reset.',
        tags=('startup', 'cold', 'engine', 'ramp', 'natops', 'jester'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Pre-Start & Right/Left Crank',
                instruction='Set PILOT Parking Brake Handle and PILOT Oxygen On, close canopy, crank Right engine (PILOT Engine Crank -> R, idle at 20% RPM -> 62-78% RPM), then repeat for Left engine (or Auto Start).',
                control_queries=('PILOT Parking Brake Handle', 'PILOT Oxygen On', 'PILOT Engine Crank', 'Auto Start'),
                telemetry_checks=('engine.RPM.right > 62', 'engine.RPM.left > 62')
            ),
            WorkflowStep(
                phase='2. Post-Start SAS & Master Reset',
                instruction='Enable Pitch/Roll/Yaw SAS switches, Air Source BOTH ENG, keep wings overswept on carrier deck until catapult, and press PILOT Master Reset.',
                control_queries=('PILOT Pitch SAS', 'PILOT Roll SAS', 'PILOT Yaw SAS', 'PILOT Master Reset'),
                telemetry_checks=('PLT_MASTER_RESET',)
            )
        )
    )
    carrier_launch = WorkflowSpec(
        workflow_id='carrier_launch',
        aircraft_family='F-14B',
        title='F-14B Supercarrier Deck Taxi & Catapult Launch',
        summary='Spread wings AUTO + Master Reset, full flaps, nose strut kneel, hook up, MIL/AB run-up, and Catapult Salute.',
        tags=('carrier', 'catapult', 'launch', 'takeoff', 'salute', 'kneel', 'deck'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Wings AUTO, Flaps, Kneel & Hook Up',
                instruction='At catapult set Wing Sweep AUTO, press PILOT Master Reset, lower Flaps Down, command Nose strut kneel (LCtrl+A), and Catapult Hook up (U).',
                control_queries=('TOGGLE PILOT Wing Sweep Auto Mode', 'PILOT Master Reset', 'PILOT Flaps Lever', 'Nose strut kneel', 'Catapult Hook up'),
                telemetry_checks=('mechanical.flaps.value',)
            ),
            WorkflowStep(
                phase='2. Run-Up, Catapult Salute & Clean Up',
                instruction='Advance Throttle Both to MIL/AB, command Catapult Salute (LShift+U), and on positive climb retract gear and flaps.',
                control_queries=('Throttle Both', 'Catapult Salute', 'PILOT Landing Gear Lever', 'Flaps Up'),
                telemetry_checks=('ias_mps', 'vertical_speed_mps > 3', 'mechanical.gear.value')
            )
        )
    )
    return cold_start, carrier_launch
