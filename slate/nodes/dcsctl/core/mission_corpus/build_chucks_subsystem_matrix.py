def build_chucks_subsystem_matrix(
    sim: str = "all", aircraft: str = ""
) -> tuple[SubsystemTestCase, ...]:
    if sim not in ("all", "dcs", "bms", "nuclear_option"):
        raise ValueError(f"Unknown simulator filter: {sim!r}")
    ac_q = aircraft.strip().casefold()
    return tuple(
        SubsystemTestCase(
            case_id=cid,
            sim=s,
            aircraft=ac,
            subsystem=sub,
            voice_prompt=vp,
            expect_kind=ek,
            expect_tokens=toks,
        )
        for cid, s, ac, sub, vp, ek, toks in CHUCKS_SUBSYSTEM_ROWS
        if (sim == "all" or s == sim) and (not ac_q or ac.casefold() == ac_q)
    )
