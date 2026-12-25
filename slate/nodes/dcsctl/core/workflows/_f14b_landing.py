def _f14b_landing() -> tuple[WorkflowSpec, ...]:
    return (WorkflowSpec(
        workflow_id='landing',
        aircraft_family='F-14B',
        title='F-14B Carrier Case I & Airfield Recovery',
        summary='Notify Jester (case1 recovery / ground landing), hook down for CV, gear <250 kt, full flaps & DLC <225 kt, and 15-unit AoA approach.',
        tags=('landing', 'carrier', 'case1', 'recovery', 'trap', 'approach', 'dlc'),
        tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
        steps=(
            WorkflowStep(
                phase='1. Recovery Call, Hook, Gear & DLC',
                instruction='Trigger Jester case1 recovery (or ground landing), lower PILOT Hook Lever for carrier, slow <250 kt for PILOT Landing Gear Lever, and <225 kt for full PILOT Flaps Lever + DLC toggle.',
                control_queries=('case1 recovery', 'ground landing', 'PILOT Hook Lever', 'PILOT Landing Gear Lever', 'PILOT Flaps Lever', 'DLC Toggle / Countermeasure Dispense'),
                telemetry_checks=('mechanical.gear.value > 0.9', 'mechanical.flaps.value > 0.8')
            ),
            WorkflowStep(
                phase='2. On-Speed 15-Unit AoA & Touchdown',
                instruction='Fly 15 units AoA using throttle and DLC for glidepath; go MIL/AB on carrier touchdown until wire trap stops aircraft, then idle (or flare/brake on airfield).',
                control_queries=('Pitch', 'Throttle Both', 'Wheel Brake both'),
                telemetry_checks=('ias_mps', 'vertical_speed_mps', 'altitude_agl_m')
            )
        )
    ),)
