def _p51d_landing_combat() -> tuple[WorkflowSpec, ...]:
    landing = WorkflowSpec(
        workflow_id='landing',
        aircraft_family='P-51D',
        title='P-51D Approach & Three-Point Landing',
        summary='Gear down <170 mph, progressive full flaps <165 mph, 110-120 mph final, three-point flare, stick-aft rollout, and gentle braking.',
        tags=('landing', 'approach', 'threepoint', 'rollout'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Gear & Progressive Flaps',
                instruction='Slow <170 mph (76 m/s) to lower Landing Gear Control Handle, and <165 mph to lower full Flaps Control Handle.',
                control_queries=('Landing Gear Control Handle', 'Flaps Control Handle'),
                telemetry_checks=('mechanical.gear.value > 0.9', 'mechanical.flaps.value > 0.8')
            ),
            WorkflowStep(
                phase='2. Three-Point Flare & Braking',
                instruction='Fly 110-120 mph final, flare to three-point attitude at idle, hold stick full aft on rollout to lock tailwheel, and apply Wheel brake Both gently.',
                control_queries=('Pitch', 'Wheel brake Both'),
                telemetry_checks=('ias_mps', 'altitude_agl_m', 'vertical_speed_mps')
            )
        )
    )
    combat = WorkflowSpec(
        workflow_id='weapons_attack',
        aircraft_family='P-51D',
        title='P-51D K-14 Gunsight & Target Attack',
        summary='Enable gun safety switch, power K-14 gyro gunsight, range wingspan, stabilize pipper on target, and fire.',
        tags=('combat', 'lock', 'enemy', 'attack', 'gunsight', 'gun', 'weapons', 'target'),
        tool_protocol=PROTOCOL_NOTE,
        steps=(
            WorkflowStep(
                phase='1. Arm Guns & K-14 Sight',
                instruction='Select Gun safety switch ON and turn Gunsight On/Off ON; set target wingspan/range.',
                control_queries=('Gun safety switch (rotary)', 'Gunsight On/Off'),
                telemetry_checks=('GUNSIGHT_ON_OFF',)
            ),
            WorkflowStep(
                phase='2. Track & Fire',
                instruction='Stabilize gyro pipper on bandit for 1 second, then squeeze Weapon Fire.',
                control_queries=('Weapon Fire',),
                telemetry_checks=('ias_mps', 'self.Pitch')
            )
        )
    )
    return landing, combat
