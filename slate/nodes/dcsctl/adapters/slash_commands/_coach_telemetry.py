def _coach_telemetry(profile: Path, session: str, step: WorkflowStep) -> dict[str, Any]:
    telemetry: dict[str, Any] = dict(flight_observation.snapshot(profile).get('fields', {}))
    bios_keys = [m.group(1) for chk in step.telemetry_checks if (m := re.match(r'^([A-Z][A-Z0-9_]+)', chk.strip()))]
    if bios_keys:
        try:
            raw = dcs_tools.observe(profile, bios_keys)
            if raw.get('session') in (None, '', session):
                for k, v in (raw.get('observed') or raw.get('fields') or {}).items():
                    if isinstance(v, dict) and not v.get('unavailable') and v.get('state', 'fresh') == 'fresh' and v.get('value') is not None:
                        telemetry[k] = v['value']
        except (DcsctlError, OSError, ValueError):
            pass
    return telemetry
