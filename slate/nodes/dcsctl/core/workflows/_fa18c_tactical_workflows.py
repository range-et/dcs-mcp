def _fa18c_tactical_workflows() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            workflow_id='radar_lock',
            aircraft_family='FA-18C_hornet',
            title='F/A-18C AN/APG-73 Enemy Radar Lock & Weapons (Chuck Guide)',
            summary='Master Arm ARM, A/A Master Mode, HOTAS AMRAAM/Sidewinder/Gun select, and lock via BVR TDC Depress (LTWS/STT), JHMCS Helmet HACQ/LHACQ, or ACM BST/VACQ/WACQ.',
            tags=('combat', 'lock', 'enemy', 'radar', 'bvr', 'acm', 'hacq', 'vacq', 'wacq', 'amraam', 'hornet', 'target'),
            tool_protocol='Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls; observe telemetry_checks before and after each action.',
            steps=(
                WorkflowStep(
                    phase='1. Master Arm, A/A Mode & Weapon Select',
                    instruction='Set Master Arm Switch - ARM/SAFE to ARM (M), press Master Mode Button - A/A (1), ensure Radar knob is OPR, and choose weapon via Select AMRAAM, Select Sidewinder, or Select Gun.',
                    control_queries=('Master Arm Switch - ARM/SAFE', 'Master Mode Button - A/A', 'Select AMRAAM', 'Select Sidewinder', 'Select Gun'),
                    telemetry_checks=('MASTER_ARM_SW', 'MASTER_MODE_AA')
                ),
                WorkflowStep(
                    phase='2. BVR TDC Lock (>10 nm) or Instant JHMCS/ACM Lock',
                    instruction='For BVR press Sensor Control Switch - Right to slave TDC to RDR ATTK DDI, adjust Radar Elevation Control, slew TDC (; . , /) onto brick, and press Throttle Designator Controller - Depress (Enter: once=LTWS, twice=STT). For close/helmet lock press Sensor Control Switch - Fwd (<0.8s HACQ 10nm / >0.8s LHACQ 40nm with HMD, or BST -> Aft VACQ / Left WACQ with HMD off); Undesignate drops lock, fire with Weapon Release Button or Gun Trigger.',
                    control_queries=('Sensor Control Switch - Right', 'Throttle Designator Controller - Depress', 'Sensor Control Switch - Fwd', 'Sensor Control Switch - Aft', 'Sensor Control Switch - Left', 'Radar Elevation Control', 'Undesignate/Nose Wheel Steer Switch', 'Weapon Release Button', 'Gun Trigger - SECOND DETENT'),
                    telemetry_checks=('ias_mps', 'self.Heading', 'self.Pitch')
                )
            )
        ),
    )
