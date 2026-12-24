def _fa18c_cold_start() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            workflow_id='cold_start',
            aircraft_family='FA-18C_hornet',
            title='F/A-18C Hornet Cold Start (Chuck Guide)',
            summary='Battery & APU ON, right engine crank at 25% RPM, DDIs/HUD/OBOGS, 360-deg Bleed Air cycle, INS CV/GND alignment, left engine crank, HALF flaps, FCS RESET, and T/O TRIM.',
            tags=('startup', 'cold', 'engine', 'apu', 'ins', 'fcs', 'hornet'),
            tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
            steps=(
                WorkflowStep(
                    phase='1. Battery, APU & Right Engine Crank',
                    instruction='Set Parking Brake, Master Arm SAFE, Battery Switch ON, and APU Control Switch ON; wait for green APU READY light, set Engine Crank Switch RIGHT, and move right throttle to IDLE at >=25% RPM.',
                    control_queries=('Battery Switch', 'APU Control Switch', 'Engine Crank Switch', 'Master Arm Switch'),
                    telemetry_checks=('BATTERY_SW', 'APU_READY_LT', 'engine.RPM.right > 60')
                ),
                WorkflowStep(
                    phase='2. Avionics, Bleed Air, INS, Left Crank & FCS Trim',
                    instruction='Power DDIs/AMPCD/HUD, OBOGS ON, cycle Bleed Air Knob 360 deg to NORM, set INS Switch to CV (carrier) or GND (shore) + STD HDG (then IFA), crank Left Engine to IDLE, set FLAP Switch - HALF, press FCS RESET Button, and hold T/O TRIM.',
                    control_queries=('Bleed Air Knob', 'INS Switch', 'FLAP Switch - HALF', 'FCS RESET Button'),
                    telemetry_checks=('engine.RPM.left > 60', 'INS_SW', 'FLAP_SW')
                )
            )
        ),
    )
