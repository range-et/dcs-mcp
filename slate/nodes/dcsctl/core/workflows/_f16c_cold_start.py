def _f16c_cold_start() -> tuple[WorkflowSpec, ...]:
    spec = WorkflowSpec(
        workflow_id='cold_start',
        aircraft_family='F-16C_50',
        title='F-16C Viper Cold Start (Chuck Guide)',
        summary='MAIN PWR BATT/MAIN PWR, FUEL MASTER & ENGINE FEED NORM, AIR SOURCE NORM, JFS START 2, throttle IDLE at 20% RPM, Avionics Power ON, INS STOR HDG to NAV, FCR/RWR/HMCS, and Canopy close/lock.',
        tags=('startup', 'cold', 'engine', 'jfs', 'ins', 'viper', 'f16'),
        tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
        steps=(
            WorkflowStep(
                phase='1. Electrical Power, Fuel & JFS Engine Start',
                instruction='Set Master Arm OFF, MAIN PWR Switch to MAIN PWR, FUEL MASTER Switch to MASTER, ENGINE FEED Knob to NORM, AIR SOURCE Knob to NORM, and JFS Switch to START 2; wait for JFS RUN light and >=20% RPM, then advance Throttle to IDLE.',
                control_queries=('MAIN PWR Switch', 'ENGINE FEED Knob', 'JFS Switch', 'AIR SOURCE Knob'),
                telemetry_checks=('MAIN_PWR_SW', 'engine.RPM.left > 60')
            ),
            WorkflowStep(
                phase='2. Avionics Power, INS Alignment & Canopy',
                instruction='Switch MMC, ST STA, MFD, UFC, GPS, DL, and MIDS LVT ON, rotate INS Knob to STOR HDG (then NAV once RDY), power FCR and RWR, close and lock Canopy Handle, and verify HUD & MFDs.',
                control_queries=('MMC Switch', 'MFD Switch', 'UFC Switch', 'Canopy Handle'),
                telemetry_checks=('MMC_PWR_SW', 'MFD_SW', 'UFC_SW')
            )
        )
    )
    return (spec,)
