class RouteContext(StrictModel):
    aircraft: str = ""
    flight_state: str = ""
    no_aa_radar: bool = False
    candidates: tuple[str, ...] = ()
