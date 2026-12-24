def _f15c_landing() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            aircraft_family='F-15C',
            tool_protocol='PROTOCOL_NOTE',
            workflow_id='landing',
            title='F-15C / FC3 ILS & Visual Landing',
            summary='Navigation/ILS mode, airbrake deceleration <125 m/s, gear and landing flaps down, ~72 m/s final, flare, idle, and braking.',
            tags=('landing', 'approach', 'ils', 'touchdown', 'rollout'),
            steps=(
                WorkflowStep(
                    phase='1. Approach Mode & Deceleration',
                    instruction='Select (1) Navigation Modes, reduce throttle (+0.6..+0.8), and use Airbrake On to slow below 125 m/s IAS.',
                    control_queries=('(1) Navigation Modes', 'Airbrake On', 'Airbrake Off', 'Throttle Both'),
                    telemetry_checks=('ias_mps < 125', 'altitude_agl_m')
                ),
                WorkflowStep(
                    phase='2. Gear, Flaps & Flare Rollout',
                    instruction='Extend Landing Gear Down and Flaps Landing Position, fly ~70-75 m/s final, flare at threshold, set Throttle Both idle (+1.0), aerobrake, then apply Wheel Brake On.',
                    control_queries=('Landing Gear Down', 'Flaps Landing Position', 'Pitch', 'Wheel Brake On'),
                    telemetry_checks=('mechanical.gear.value > 0.9', 'mechanical.flaps.value > 0.5', 'vertical_speed_mps')
                )
            )
        ),
    )
