def _fa18c_takeoff() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            workflow_id='takeoff',
            aircraft_family='FA-18C_hornet',
            title='F/A-18C Hornet Shore Takeoff (Chuck Guide)',
            summary='Anti-Skid ON, HALF flaps, NWS lineup, hold brakes to 80% RPM then MAX AB, pull to 7 deg AoA at ~150 kts, gear up <240 kts, and flaps AUTO.',
            tags=('takeoff', 'shore', 'departure', 'runway', 'hornet'),
            tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
            steps=(
                WorkflowStep(
                    phase='1. Half Flaps, NWS Lineup & AB Run-Up',
                    instruction='Verify Anti-Skid ON, FLAP Switch - HALF, Launch Bar RETRACT, steer onto centerline with Undesignate/Nose Wheel Steer Switch, hold Wheel Brake to 80% RPM, then release and advance Throttle to MAX AB (-1.0).',
                    control_queries=('FLAP Switch - HALF', 'Undesignate/Nose Wheel Steer Switch', 'Wheel Brake - ON/OFF', 'Throttle Both'),
                    telemetry_checks=('ias_mps', 'self.Heading')
                ),
                WorkflowStep(
                    phase='2. Rotate ~150 kts (7 deg AoA) & Clean Up',
                    instruction='At ~150 kts (77 m/s) pull stick to 7 deg AoA until HUD waterline rises above horizon; on positive climb retract Landing Gear Control Handle - UP (<240 kts) and set FLAP Switch - AUTO.',
                    control_queries=('Pitch', 'Landing Gear Control Handle - UP', 'FLAP Switch - AUTO'),
                    telemetry_checks=('ias_mps >= 77', 'vertical_speed_mps > 3', 'mechanical.gear.value')
                )
            )
        ),
    )
