class SubsystemTestCase(StrictModel):
    case_id: str
    sim: SimId
    aircraft: str
    subsystem: str
    voice_prompt: str
    expect_kind: Literal[
        "control",
        "jester",
        "workflow",
        "power",
        "repeat_refuse",
        "repeat_exec",
        "block_non_radar",
    ]
    expect_tokens: tuple[str, ...] = ()
