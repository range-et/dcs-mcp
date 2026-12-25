def observe(profile: Path, identifiers: list[str]) -> dict[str, Any]:
    if not 1 <= len(identifiers) <= 30:
        raise InvalidInputError("Read between 1 and 30 telemetry fields at a time.")
    state = identity(profile)
    snapshot = bios.snapshot(
        profile, state["aircraft"], identifiers, seconds=2, transport="tcp", wait_for_fields=True
    )
    return {**snapshot, "simulator_status": state}
