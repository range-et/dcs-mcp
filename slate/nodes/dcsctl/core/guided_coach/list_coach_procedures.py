def list_coach_procedures(aircraft: str, sim: str = 'dcs') -> list[dict[str, object]]:
    raw_ac = aircraft.strip()
    sim_l = sim.strip().lower()
    ac = 'BMS_F16' if sim_l == 'bms' else ('NUCLEAR_OPTION' if sim_l == 'nuclear_option' else COACH_AIRCRAFT_ALIASES.get(raw_ac, raw_ac))
    procs = COACH_PROCEDURES.get(ac)
    if not procs:
        return []
    return [{'procedure_id': pid, 'title': title, 'steps': len(steps), 'exit_criteria': exit_crit}
            for pid, (title, exit_crit, steps) in procs.items()]
