class RouteContext(StrictModel):
    aircraft: str = ""
    flight_state: str = ""
    no_aa_radar: bool = False
    is_dcs: bool = True
    supports_power: bool = True
    candidates: tuple[str, ...] = ()
