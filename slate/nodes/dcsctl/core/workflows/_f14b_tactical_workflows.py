def _f14b_tactical_workflows() -> tuple[WorkflowSpec, ...]:
    return (
        WorkflowSpec(
            aircraft_family='F-14B',
            workflow_id='radar_lock',
            title='F-14B Enemy Radar Lock & Weapons (Pilot ACM + Jester BVR)',
            summary='Arm Master Arm, select AIM-54/AIM-7/AIM-9/Gun on stick, and acquire lock via Pilot PAL (15 nm), VSL/PLM (5 nm dogfight), or Jester BVR STT/TWS.',
            tags=('combat', 'lock', 'enemy', 'radar', 'bvr', 'acm', 'pal', 'vsl', 'plm', 'jester', 'phoenix', 'sparrow', 'sidewinder'),
            tool_protocol=PROTOCOL_NOTE,
            steps=(
                WorkflowStep(
                    phase='1. Master Arm & Stick Weapon Select',
                    instruction='Lift PILOT Master Arm Cover, set PILOT Master Arm Switch ON, enable A/A mode (Enable ACM guns AA = 1), and select Sparrow/Phoenix, Sidewinder, or Gun on stick selector.',
                    control_queries=('PILOT Master Arm Cover', 'PILOT Master Arm Switch', 'Enable ACM guns AA', 'Weapon Selector Sparrow or Phoenix Missiles', 'Weapon Selector Sidewinder Missiles', 'Weapon Selector Gun'),
                    telemetry_checks=('PLT_MASTER_ARM_COVER', 'PLT_MASTER_ARM_SW')
                ),
                WorkflowStep(
                    phase='2. Pilot WVR/Mid-Range Auto-Lock (<= 15 NM)',
                    instruction='Within 15 NM use Target designate fwd / PAL (8-bar +/-20 deg auto-lock); within 5 NM dogfight use PLM button (boresight ADL cross) or pilot VSL (value=1 for vertical scan lock).',
                    control_queries=('Target designate fwd / PAL', 'PLM button', 'pilot VSL'),
                    telemetry_checks=('self.Heading', 'self.Pitch')
                ),
                WorkflowStep(
                    phase='3. Jester BVR Lock (> 15 NM) & Launch',
                    instruction='Beyond 15 NM set Jester TID range (0.2=50nm, 0.3=100nm) and Jester radar track target id (0.01..0.99) or radar azimuth/elevation; verify lock/hot trigger and launch.',
                    control_queries=('Jester TID range', 'Jester WCS', 'Jester radar track target id', 'Jester radar drop track', 'Jester wpn aa launch'),
                    telemetry_checks=('ias_mps', 'altitude_msl_m')
                )
            )
        ),
    )
