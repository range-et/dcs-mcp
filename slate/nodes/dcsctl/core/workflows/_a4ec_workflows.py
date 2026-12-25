def _a4ec_workflows() -> tuple[WorkflowSpec, ...]:
    cold_start = WorkflowSpec(
        workflow_id='cold_start',
        title='A-4E-C Skyhawk Cold Start',
        summary='Connect ground air/power, throttle OFF, starter button press, advance throttle to IGN at 5% RPM and IDLE at 15% RPM, close canopy, and enable AFCS/radars.',
        aircraft_family='A-4E-C',
        tool_protocol=PROTOCOL_NOTE,
        tags=('startup', 'cold', 'engine', 'skyhawk', 'a4e'),
        steps=(
            WorkflowStep(
                phase='1. Ground Air, Starter & Throttle Idle',
                instruction='Request ground electrical power and air supply, verify Throttle OFF, press Starter Button, advance Throttle to IGN at 5% RPM and IDLE at 15% RPM, wait for 55% idle RPM.',
                control_queries=('Starter', 'Throttle', 'Fuel Control'),
                telemetry_checks=('engine.RPM.left > 50',),
            ),
            WorkflowStep(
                phase='2. Canopy, Avionics & Flight Controls',
                instruction='Close Canopy, disconnect ground power/air, enable Radar/TACAN/Lights as needed, and verify Flaps and Trim.',
                control_queries=('Canopy', 'Radar', 'Flaps'),
                telemetry_checks=('mechanical.canopy.value',),
            ),
        ),
    )
    takeoff = WorkflowSpec(
        workflow_id='takeoff',
        title='A-4E-C Skyhawk Takeoff',
        summary='Half flaps, 6 deg nose-up trim, full throttle roll, rotate ~130 kt, retract gear and flaps before 220 kt.',
        aircraft_family='A-4E-C',
        tool_protocol=PROTOCOL_NOTE,
        tags=('takeoff', 'departure', 'launch', 'skyhawk', 'a4e'),
        steps=(
            WorkflowStep(
                phase='1. Lineup, Rotate & Clean Up',
                instruction='Set Flaps HALF, hold brakes to 100% RPM, release and rotate smoothly at ~130 kt, then raise Landing Gear Handle and Flaps UP on positive climb before 220 kt.',
                control_queries=('Flaps', 'Landing Gear', 'Throttle'),
                telemetry_checks=('ias_mps > 65', 'vertical_speed_mps > 2', 'mechanical.gear.value < 0.1'),
            ),
        ),
    )
    landing = WorkflowSpec(
        workflow_id='landing',
        title='A-4E-C Skyhawk Approach & Landing',
        summary='Decelerate below 220 kt with speedbrake, drop gear & full flaps, fly on-speed AoA donut (~125-135 kt), touchdown and brake.',
        aircraft_family='A-4E-C',
        tool_protocol=PROTOCOL_NOTE,
        tags=('landing', 'approach', 'carrier', 'recovery', 'skyhawk', 'a4e'),
        steps=(
            WorkflowStep(
                phase='1. Speedbrake, Gear, Full Flaps & Touchdown',
                instruction='Extend Speedbrake below 220 kt, lower Landing Gear and Full Flaps (and Hook for carrier), fly on-speed AoA to touchdown, then idle and brake.',
                control_queries=('Speedbrake', 'Landing Gear', 'Flaps', 'Hook'),
                telemetry_checks=('ias_mps < 115', 'mechanical.gear.value > 0.9'),
            ),
        ),
    )
    return cold_start, takeoff, landing
