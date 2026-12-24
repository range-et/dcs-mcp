def telemetry_fields(profile: Path, query: str = "", offset: int = 0) -> dict[str, Any]:
    if not 0 <= offset <= 20000:
        raise InvalidInputError("Invalid telemetry offset.")
    state = identity(profile)
    catalog = bios.load_catalog(bios.definitions(profile), state["aircraft"])
    found = [
        c
        for c in catalog.controls
        if c.outputs and matches(c.identifier + " " + c.description + " " + c.category, query)
    ]
    return {
        "aircraft": state["aircraft"],
        "session": state["session"],
        "total": len(found),
        "fields": [
            {
                "id": c.identifier,
                "description": c.description,
                "outputs": [o.model_dump(mode="json") for o in c.outputs],
            }
            for c in found[offset : offset + 30]
        ],
    }
