def _f15c_start_takeoff() -> tuple[WorkflowSpec, ...]:
    cold_start = WorkflowSpec(
        workflow_id='cold_start',
        aircraft_family='F-15C',
        title='F-15C / FC3 Cold Start',
        summary='Electrical power, canopy close, throttle idle (+1.0), combined engine start, and >60% RPM idle check.',
        tags=('startup', 'cold', 'engine', 'ramp'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Power & Canopy',
                instruction='Set Throttle Both to idle (+1.0), turn Electric Power Switch ON once, and close canopy.',
                control_queries=('Electric Power Switch', 'Canopy Open/Close', 'Throttle Both'),
                telemetry_checks=('engine.RPM.left == 0', 'mechanical.canopy.value')
            ),
            WorkflowStep(
                phase='2. Engine Start & Idle Check',
                instruction='Trigger Engines Start and wait ~90-100 sim seconds until both engines stabilize above 60% RPM (~67% idle, ~500 C EGT); enable lights/flaps as needed.',
                control_queries=('Engines Start', 'Toggle navigation lights', 'Flaps Up/Down'),
                telemetry_checks=('engine.RPM.left > 60', 'engine.RPM.right > 60')
            )
        )
    )
    takeoff = WorkflowSpec(
        workflow_id='takeoff',
        aircraft_family='F-15C',
        title='F-15C / FC3 Runway Takeoff & Climb',
        summary='Max thrust (-1.0), +0.15..+0.20 pitch pulse at 75 m/s IAS, gear/flaps cleanup, and throttle back out of afterburner.',
        tags=('takeoff', 'departure', 'climb', 'runway'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Roll & Rotate (~75 m/s)',
                instruction='Align runway with neutral stick/rudder, advance Throttle Both to -1.0, and near 75 m/s IAS apply a short +0.15..+0.20 pitch pulse to ~10 deg nose up.',
                control_queries=('Throttle Both', 'Pitch', 'Roll', 'Rudder'),
                telemetry_checks=('ias_mps >= 75', 'self.Pitch')
            ),
            WorkflowStep(
                phase='2. Clean Up & Climb Thrust',
                instruction='Confirm positive vertical_speed_mps and AGL climb, retract Landing Gear Up and Flaps Up, and pull throttle to +0.2..+0.4 for 160-200 m/s climb.',
                control_queries=('Landing Gear Up', 'Flaps Up', 'Throttle Both'),
                telemetry_checks=('vertical_speed_mps > 3', 'mechanical.gear.value')
            )
        )
    )
    return cold_start, takeoff
