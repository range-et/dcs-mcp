def _f16c_takeoff_landing() -> tuple[WorkflowSpec, ...]:
    takeoff = WorkflowSpec(
        aircraft_family='F-16C_50',
        workflow_id='takeoff',
        title='F-16C Viper Takeoff',
        summary='Verify canopy locked, NWS off above 70 kt, MIL/AB rotation at 150-165 kt to 10 deg pitch, and gear up before 250 kt.',
        tags=('takeoff', 'departure', 'launch', 'viper', 'f16'),
        tool_protocol='Read-only procedure guide: observe speed, pitch, and gear telemetry before raising gear.',
        steps=(
            WorkflowStep(
                phase='1. Roll, Rotate & Gear Up',
                instruction='Confirm Canopy closed and Master Arm OFF, advance Throttle to MIL or full AB, disengage NWS around 70 kt, rotate smoothly at 150-165 kt to 10 deg pitch, and raise LG Handle - UP on positive climb before 250 kt.',
                control_queries=('LG Handle - UP', 'Throttle', 'Canopy Handle'),
                telemetry_checks=('ias_mps > 77', 'vertical_speed_mps > 2', 'GEAR_HANDLE == 0')
            ),
        )
    )
    landing = WorkflowSpec(
        aircraft_family='F-16C_50',
        workflow_id='landing',
        title='F-16C Viper Approach & Landing',
        summary='Decelerate below 300 kt with speedbrake, lower LG Handle DN, fly 11-13 deg AoA E-bracket to touchdown, and hold aerobraking pitch before braking.',
        tags=('landing', 'approach', 'recovery', 'viper', 'f16'),
        tool_protocol='Read-only procedure guide: verify speed < 300 kt before extending landing gear.',
        steps=(
            WorkflowStep(
                phase='1. Gear Down, 13 deg AoA & Aerobrake',
                instruction='Extend SPD BRK below 300 kt, lower LG Handle - DN, place Flight Path Marker in HUD AoA bracket (11-13 deg), touchdown gently, hold 10-13 deg nose-high aerobrake to ~100 kt, then apply wheel brakes.',
                control_queries=('LG Handle - DN', 'SPD BRK Switch - Aft/EXTEND (Momentary)', 'Wheel Brake'),
                telemetry_checks=('ias_mps < 154', 'GEAR_HANDLE == 1')
            ),
        )
    )
    return takeoff, landing
