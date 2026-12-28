class RadarGridState(StrictModel):
    target_index: int = 0
    attempt: int = 0
    tried_cells: tuple[str, ...] = ()
    current_mode: str = "RWS"
    current_range_nm: int = 40
    current_elev_offset: int = 0
    locked: bool = False
    exhausted: bool = False
    diagnosis: str = ""
