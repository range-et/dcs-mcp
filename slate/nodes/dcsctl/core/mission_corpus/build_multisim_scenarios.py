def build_multisim_scenarios(sim: str = "all") -> tuple[TacticalScenario, ...]:
    if sim not in ("all", "dcs", "bms", "nuclear_option"):
        raise ValueError(f'Unknown simulator filter: {sim!r}')
    return tuple(
        TacticalScenario(
            scenario_id=sid,
            sim=s,
            domain=dom,
            situation=sit,
            aircraft=ac,
            summary=desc,
            voice_prompts=prompts
        )
        for sid, s, dom, sit, ac, desc, prompts in MULTISIM_TACTICAL_ROWS
        if sim == "all" or s == sim
    )
