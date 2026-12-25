def _p51d_start_takeoff() -> tuple[WorkflowSpec, ...]:
    cold_start = WorkflowSpec(
        workflow_id='cold_start',
        aircraft_family='P-51D',
        title='P-51D Merlin Cold Start',
        summary='Battery/Generator ON, fuel shut-off & booster ON, mixture cut-off, prime 3-4s, crank starter, and mixture RUN on catch.',
        tags=('startup', 'cold', 'engine', 'merlin', 'ramp'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Electrical & Fuel',
                instruction='Turn Battery ON, Generator ON, Fuel Shut-Off Valve ON, and Fuel Booster On/Off ON.',
                control_queries=('Battery', 'Generator', 'Fuel Shut-Off Valve', 'Fuel Booster On/Off'),
                telemetry_checks=('BATTERY', 'GENERATOR')
            ),
            WorkflowStep(
                phase='2. Prime, Starter & Mixture RUN',
                instruction='Hold Primer Activate 3-4s with Mixture Control in CUT-OFF, engage Starter Switch Cover + Starter, and set Mixture Control to RUN as engine catches.',
                control_queries=('Primer Activate', 'Starter Switch Cover', 'Mixture Control'),
                telemetry_checks=('engine.RPM.left > 600',)
            )
        )
    )
    takeoff = WorkflowSpec(
        workflow_id='takeoff',
        aircraft_family='P-51D',
        title='P-51D Taildragger Takeoff',
        summary='5 deg right rudder trim, stick-aft tailwheel lock, smooth throttle advance to 61 inHg with right rudder, and gear up on climb.',
        tags=('takeoff', 'taildragger', 'departure', 'runway'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Right Rudder Trim & Tailwheel Lock',
                instruction='Set Rudder Trim 5 deg right, flaps UP, and hold stick aft to keep tailwheel locked on lineup.',
                control_queries=('Rudder Trim', 'Flaps Control Handle', 'Pitch', 'Rudder'),
                telemetry_checks=('self.Heading',)
            ),
            WorkflowStep(
                phase='2. Power Roll & Gear Up',
                instruction='Advance Throttle smoothly countering left yaw with right rudder, liftoff ~105 mph (47 m/s), and raise Landing Gear Control Handle on positive climb.',
                control_queries=('Throttle', 'Rudder', 'Landing Gear Control Handle'),
                telemetry_checks=('ias_mps > 46', 'vertical_speed_mps > 2', 'mechanical.gear.value')
            )
        )
    )
    return cold_start, takeoff
