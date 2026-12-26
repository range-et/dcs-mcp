def _f16c_tactical_workflows() -> tuple[WorkflowSpec, ...]:
    spec = WorkflowSpec(
        workflow_id='radar_lock',
        aircraft_family='F-16C_50',
        title='F-16C Viper Air-to-Air Radar Lock (BVR / DGFT)',
        summary='Select Master Arm ARM, press DOGFIGHT switch for DGFT guns/ACM mode (or ICP A-A for BVR), press TMS Up to lock (ACM Bore), TMS Right for ACM 30x20 HUD scan, TMS Down to break lock, and FCR Switch for radar power.',
        tags=('radar', 'lock', 'unlock', 'combat', 'bvr', 'acm', 'bore', 'dogfight', 'dgft', 'gun', 'guns', 'amraam', 'tms', 'fcr', 'viper', 'f16'),
        tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; execute requested radar, lock, or dogfight controls directly without asking for confirmation.',
        steps=(
            WorkflowStep(
                phase='1. A-A Mode, Master Arm & FCR Lock',
                instruction='Set MASTER ARM Switch - MASTER ARM, select DOGFIGHT/Missile Override Switch - DOGFIGHT (or ICP Master Mode Button - A-A), enable FCR Switch - FCR if off, and press Target Management Switch - Up to lock (ACM Bore), Target Management Switch - Right for ACM 30x20 HUD scan, or Target Management Switch - Down to unlock/break lock.',
                control_queries=('Target Management Switch - Up', 'Target Management Switch - Down', 'Target Management Switch - Right', 'DOGFIGHT/Missile Override Switch - DOGFIGHT', 'DOGFIGHT/Missile Override Switch - CENTER', 'MASTER ARM Switch - MASTER ARM', 'ICP Master Mode Button - A-A', 'FCR Switch - FCR'),
                telemetry_checks=('MASTER_ARM_SW',),
            ),
        ),
    )
    return (spec,)
