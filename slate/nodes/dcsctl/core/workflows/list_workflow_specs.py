def list_workflow_specs(aircraft: str = "") -> tuple[WorkflowSpec, ...]:
    all_specs = (
        *_f15c_start_takeoff(),
        *_f15c_landing(),
        *_f15c_tactical_workflows(),
        *_f14b_start_launch(),
        *_f14b_landing(),
        *_f14b_tactical_workflows(),
        *_fa18c_cold_start(),
        *_fa18c_takeoff(),
        *_fa18c_carrier_launch(),
        *_fa18c_landing(),
        *_fa18c_tactical_workflows(),
        *_f16c_cold_start(),
        *_f16c_takeoff_landing(),
        *_f16c_tactical_workflows(),
        *_p51d_start_takeoff(),
        *_p51d_landing_combat(),
        *_a4ec_workflows(),
        *_f22a_workflows(),
    )
    fam = family_for_aircraft(aircraft)
    if not fam:
        return all_specs
    return tuple(w for w in all_specs if w.aircraft_family.lower() == fam.lower())
