def build_coach_session(aircraft: str, procedure: str, session: str = "") -> CoachSession | None:
    ac = COACH_AIRCRAFT_ALIASES.get(aircraft.strip(), aircraft.strip())
    procs = COACH_PROCEDURES.get(ac)
    if not procs:
        return None
    norm = re.sub(r'[\s/-]+', '_', procedure.strip().lower()).strip('_')
    picked = norm if norm in procs else ''
    if not picked:
        for pid, aliases in PROCEDURE_ALIASES.items():
            if pid in procs and any(a in norm or norm == a for a in aliases):
                picked = pid
                break
    if not picked:
        return None
    title, raw_steps = procs[picked]
    steps = tuple(
        CoachStep(
            step_index=i,
            title=s['title'],
            instruction=s['instruction'],
            control_query=s.get('control_query', ''),
            bios_field=s.get('bios_field', ''),
            bios_target=s.get('bios_target', ''),
            flight_check=s.get('flight_check', ''),
            keybind=s.get('keybind', '')
        )
        for i, s in enumerate(raw_steps)
    )
    return CoachSession(
        procedure_id=picked,
        title=title,
        aircraft=aircraft.strip(),
        session=session,
        steps=steps,
        current_index=0,
        completed=len(steps) == 0
    )
