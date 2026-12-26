def list_workflow_specs(aircraft: str = "") -> tuple[WorkflowSpec, ...]:
    all_specs = (*_f15c_start_takeoff(), *_f15c_landing(), *_f15c_tactical_workflows(),
                 *_f14b_start_launch(), *_f14b_landing(), *_f14b_tactical_workflows(),
                 *_fa18c_cold_start(), *_fa18c_takeoff(), *_fa18c_carrier_launch(),
                 *_fa18c_landing(), *_fa18c_tactical_workflows(), *_f16c_cold_start(),
                 *_f16c_takeoff_landing(), *_f16c_tactical_workflows(),
                 *_p51d_start_takeoff(), *_p51d_landing_combat(), *_a4ec_workflows(),
                 *_f22a_workflows(), *_chucks_extra_workflows())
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
        blocked.add("radar_lock")
    if not caps.carrier_capable:
        blocked.add("carrier_launch")
    if caps.aar_type == "none":
        blocked.add("aar_refuel")
    if not caps.ag_capable:
        blocked.add("air_to_ground")
    if not caps.armed:
        blocked.update({"weapons_attack", "radar_lock", "air_to_ground"})
    return tuple(w for w in specs if w.workflow_id not in blocked)
