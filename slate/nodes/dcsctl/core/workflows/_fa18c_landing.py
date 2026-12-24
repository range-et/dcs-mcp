def _fa18c_landing() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            workflow_id='landing',
            aircraft_family='FA-18C_hornet',
            title='F/A-18C Carrier Case I & Airfield Recovery (Chuck Guide)',
            summary='Anti-Skid OFF, Hook DOWN + CARRIER bypass, break/slow <250 kts, Gear DOWN + FULL flaps, trim to 8.1-deg AoA HUD E-bracket, throttle for meatball, and MIL power on trap.',
            tags=('landing', 'carrier', 'case1', 'recovery', 'trap', 'ebracket', 'hornet'),
            tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
            steps=(
                WorkflowStep(
                    phase='1. Hook, Break & Dirty-Up (<250 kts)',
                    instruction='Set Anti-Skid OFF, Hook Lever DOWN (H) and HOOK BYPASS CARRIER (or Anti-Skid ON + FIELD ashore); use Speed Brake Switch - EXTEND to slow <250 kts, lower Landing Gear Control Handle - DOWN and FLAP Switch - FULL.',
                    control_queries=('Hook Lever', 'Arresting Hook Handle - Cycle', 'HOOK BYPASS Switch', 'Speed Brake Switch - EXTEND', 'Landing Gear Control Handle - DOWN', 'FLAP Switch - FULL'),
                    telemetry_checks=('HOOK_LEVER', 'FLP_LG_FULL_FLAPS_LT', 'mechanical.gear.value > 0.9')
                ),
                WorkflowStep(
                    phase='2. On-Speed 8.1-deg AoA E-Bracket & Deck Trap',
                    instruction='Trim pitch to center velocity vector inside HUD E-bracket (8.1 deg on-speed AoA) and fly glidepath/IFLOLS meatball strictly with throttle; slam throttle to MIL power on deck touchdown for bolter safety until wire stops aircraft, then idle.',
                    control_queries=('Pitch', 'Throttle Both', 'Wheel Brake - ON/OFF'),
                    telemetry_checks=('ias_mps', 'vertical_speed_mps', 'altitude_agl_m')
                )
            )
        ),
    )
