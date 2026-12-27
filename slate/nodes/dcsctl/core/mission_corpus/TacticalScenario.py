class TacticalScenario(StrictModel):
    scenario_id: str
    sim: SimId
    domain: str
    situation: str
    aircraft: str
    summary: str
    voice_prompts: tuple[str, ...] = ()
