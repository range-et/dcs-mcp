def extract_route_signals(system: str) -> RouteContext:
    aircraft = ''
    flight_state = ''
    direct: list[str] = []
    wf_cands: list[str] = []
    for ln in system.splitlines():
        s = ln.strip()
        if s.startswith('Live aircraft: ') and not aircraft:
            aircraft = s.removeprefix('Live aircraft: ').split('. ', 1)[0]
        elif s.startswith('Flight state:') and not flight_state:
            flight_state = s
        elif s.startswith('- ') and not s.startswith('- [BLOCKED]'):
            (wf_cands if '[workflow' in s else direct).append(s)
    ac_id = aircraft.split(' [', 1)[0].split(' (', 1)[0].strip()
    sensor_no_rad = any(
        ln.strip().startswith('Sensors:') and bool(re.search(r'no\s+a/a\b[^\n]*radar|\bno\s+radar\b', ln, re.I))
        for ln in system.splitlines()
    )
    no_radar = (ac_id in SUPPORTED and capabilities_for_aircraft(ac_id).aa_radar == 'none') or sensor_no_rad
    cands = (*direct, *wf_cands)
    sig_text = aircraft + '\n' + '\n'.join(cands)
    is_dcs = not any(m in sig_text for m in ('- sim:bms:', '- sim:nuclear_option:', '[bms]', '[nuclear_option]', 'Falcon BMS', 'Nuclear Option'))
    supports_power = not any(m in sig_text for m in ('- sim:nuclear_option:', '[nuclear_option]', 'Nuclear Option'))
    teaching = any(ln.strip().startswith('Joker mode: TEACHING') for ln in system.splitlines())
    return RouteContext(
        aircraft=aircraft,
        flight_state=flight_state,
        no_aa_radar=no_radar,
        is_dcs=is_dcs,
        supports_power=supports_power,
        teaching_mode=teaching,
        candidates=cands
    )
