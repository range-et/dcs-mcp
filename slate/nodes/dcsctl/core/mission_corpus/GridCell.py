class GridCell(StrictModel):
    cell_id: str
    sim: SimId
    aircraft: str
    capability: str
    applicable: bool
    prune_reason: str = ""
    situation: str = ""
    voice_prompts: tuple[str, ...] = ()
    canonical_live: bool = True
