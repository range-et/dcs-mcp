def check_coach_step_done(step: CoachStep, bios_values: dict[str, int], context: FlightContext | None = None) -> bool:
    if step.bios_field and step.bios_target and step.bios_field in bios_values:
        val = bios_values[step.bios_field]
        tgt = step.bios_target.strip()
        if tgt.startswith('>='):
            return val >= int(tgt[2:])
        elif tgt.startswith('>'):
            return val > int(tgt[1:])
        elif tgt.startswith('!='):
            return val != int(tgt[2:])
        else:
            return val == int(tgt)
    fc = step.flight_check.strip().lower() if (step.flight_check and context is not None) else ''
    checks = {
        'gear_down': context.gear_down is True,
        'gear_up': context.gear_down is False,
        'flaps_down': context.flaps_down is True,
        'flaps_up': context.flaps_down is False,
        'airborne': bool(context.airborne),
        'rpm>=90': context.rpm_pct is not None and context.rpm_pct >= 90.0,
        'rpm>=60': context.rpm_pct is not None and context.rpm_pct >= 60.0,
        'speed<250': context.ias_kt is not None and context.ias_kt < 250.0,
        'speedbrake_out': context.speedbrake_out is True,
        'speedbrake_in': context.speedbrake_out is False,
        'master_arm_on': 'Master Arm ARM' in context.cockpit_notes,
        'master_arm_safe': 'Master Arm SAFE' in context.cockpit_notes
    } if context is not None else {}
    return checks.get(fc, False)
