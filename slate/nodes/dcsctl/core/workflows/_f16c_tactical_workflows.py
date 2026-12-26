def _f16c_tactical_workflows() -> tuple[WorkflowSpec, ...]:
    step = WorkflowStep(
        phase='1. A-A Mode, Master Arm & FCR Lock',
        instruction='Set MASTER ARM Switch to MASTER ARM, select ICP Master Mode Button - A-A (or DOGFIGHT/Missile Override Switch), slew FCR cursor over target, and press TMS Up to bug/STT lock.',
        control_queries=('Target Management Switch - Up', 'Target Management Switch - Down', 'MASTER ARM Switch - MASTER ARM', 'ICP Master Mode Button - A-A', 'DOGFIGHT/Missile Override Switch - DOGFIGHT'),
        telemetry_checks=('MASTER_ARM_SW',)
    )
    spec = WorkflowSpec(
        workflow_id='radar_lock',
        aircraft_family='F-16C_50',
        title='F-16C Viper Air-to-Air Radar Lock (BVR / DGFT)',
        summary='Select Master Arm ARM, press ICP A-A or DOGFIGHT/MRM override, slew FCR cursor over bandit, and press TMS Up to lock (or TMS Down to break).',
        tags=('radar', 'lock', 'combat', 'bvr', 'acm', 'dogfight', 'amraam', 'viper', 'f16'),
        tool_protocol='Read-only procedure guide: confirm Master Arm and A-A/DGFT mode before radar lock actions.',
        steps=(step,)
    )
    return (spec,)
