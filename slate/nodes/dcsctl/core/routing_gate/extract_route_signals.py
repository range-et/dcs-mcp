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
    no_radar = 'no a/a fire-control radar' in system.lower()
    return RouteContext(aircraft=aircraft, flight_state=flight_state, no_aa_radar=no_radar, candidates=(*direct, *wf_cands))
