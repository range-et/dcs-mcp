def build_coach_session(
    aircraft: str,
    procedure: str,
    session: str = "",
    mode: Literal["coach", "auto"] = "coach",
    sim: str = "dcs",
) -> CoachSession | None:
    raw_ac = aircraft.strip()
    sim_l = sim.strip().lower() or 'dcs'
    ac = 'BMS_F16' if sim_l == 'bms' else ('NUCLEAR_OPTION' if sim_l == 'nuclear_option' else COACH_AIRCRAFT_ALIASES.get(raw_ac, raw_ac))
    procs = COACH_PROCEDURES.get(ac)
    if not procs:
        return None
    norm = re.sub(r'[\s/-]+', '_', procedure.strip().lower()).strip('_')
    norm_toks = set(norm.split('_')) if norm else set()
    picked = norm if norm in procs else ''
    if not picked and norm:
        for pid, aliases in PROCEDURE_ALIASES.items():
            if pid in procs and any(a == norm or a in norm_toks or ('_' in a and a in norm) for a in aliases):
                picked = pid
                break
    if not picked:
        return None
    title, exit_crit, raw_steps = procs[picked]
    steps = tuple(
        CoachStep(
            step_index=i,
            title=s['title'],
            instruction=s['instruction'],
            control_query=s.get('control_query', ''),
            command_query=s.get('command_query', ''),
            command_value=s.get('command_value', ''),
            repeat_count=int(s.get('repeat_count', '1')),
            bios_field=s.get('bios_field', ''),
            bios_target=s.get('bios_target', ''),
            flight_check=s.get('flight_check', ''),
            keybind=s.get('keybind', ''),
            optional=s.get('optional') == '1'
        )
        for i, s in enumerate(raw_steps)
    )
    return CoachSession(
        procedure_id=picked,
        title=title,
        aircraft=raw_ac or ac,
        session=session,
        sim=sim_l,
        mode=mode,
        exit_criteria=exit_crit,
        steps=steps,
        current_index=0,
        completed=len(steps) == 0
    )
