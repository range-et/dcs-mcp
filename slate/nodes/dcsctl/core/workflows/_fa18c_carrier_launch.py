def _fa18c_carrier_launch() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            workflow_id='carrier_launch',
            aircraft_family='FA-18C_hornet',
            title='F/A-18C Supercarrier Taxi & Catapult Launch (Chuck Guide)',
            summary='INS IFA, Anti-Skid OFF, HOOK BYPASS CARRIER, taxi folded with NWS HI, spread/lock wings, HALF flaps + 16-19 deg T/O trim, Launch Bar hookup, MIL/AB, and Catapult Salute.',
            tags=('carrier', 'catapult', 'launch', 'salute', 'launchbar', 'hornet', 'deck'),
            tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
            steps=(
                WorkflowStep(
                    phase='1. Deck Taxi (NWS HI), Spread Wings & Launch Bar',
                    instruction='Verify INS IFA, Anti-Skid OFF, HOOK BYPASS CARRIER, FLAP Switch - HALF; hold Undesignate/Nose Wheel Steer Switch for NWS HI (+/-75 deg), at catapult spread & lock Wing Fold, set weight T/O TRIM (16-19 deg), and extend Launch Bar into shuttle (Catapult Hook-Up).',
                    control_queries=('HOOK BYPASS Switch', 'FLAP Switch - HALF', 'Undesignate/Nose Wheel Steer Switch', 'Launch Bar', 'Catapult Hook-Up'),
                    telemetry_checks=('LAUNCH_BAR_SW', 'FLAP_SW')
                ),
                WorkflowStep(
                    phase='2. AB Run-Up, Catapult Salute & Clearing Turn',
                    instruction='Advance Throttle to MIL/MAX AB, wipe controls, command Catapult Salute (hands off stick as FCS sets climb attitude), raise Landing Gear Control Handle - UP (<240 kts) and FLAP Switch - AUTO, and fly 20-deg clearing turn at 500 ft / 300 kts within 7 nm.',
                    control_queries=('Throttle Both', 'Catapult Salute', 'Landing Gear Control Handle - UP', 'FLAP Switch - AUTO'),
                    telemetry_checks=('ias_mps', 'vertical_speed_mps > 3', 'FLP_LG_NOSE_GEAR_LT')
                )
            )
        ),
    )
