def list_workflow_specs(aircraft: str = "") -> tuple[WorkflowSpec, ...]:
    all_specs = _build_workflows_from_rows(WORKFLOW_ROWS)
    fam = family_for_aircraft(aircraft)
    if not fam:
        return all_specs
    specs = tuple(w for w in all_specs if w.aircraft_family.lower() == fam.lower())
    raw = {s.casefold(): s for s in SUPPORTED}.get(aircraft.strip().casefold())
    if raw is None:
        return specs
    caps = capabilities_for_aircraft(raw)
    blocked: set[str] = set()
    if caps.aa_radar == "none":
        blocked.update({"radar_lock", "wvr_radar"})
    elif caps.aa_radar == "wvr":
        blocked.add("radar_lock")
    else:
        blocked.add("wvr_radar")
    if not caps.carrier_capable:
        blocked.add("carrier_launch")
    if caps.aar_type == "none":
        blocked.add("aar_refuel")
    if not caps.ag_capable:
        blocked.add("air_to_ground")
    if not caps.has_tgp:
        blocked.add("tgp_lgb")
    if not (caps.has_cms or caps.has_rwr):
        blocked.add("defensive_ecm")
    if not caps.armed:
        blocked.update({"weapons_attack", "radar_lock", "wvr_radar", "air_to_ground", "tgp_lgb"})
    return tuple(w for w in specs if w.workflow_id not in blocked)
