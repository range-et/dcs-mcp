def gear_state(tool: catalog_tools.Tool) -> Literal["up", "down"] | None:
    # Transport exceptions for the existing verified FC3 executor, not language aliases.
    if tool.source == "native" and tool.unavailable == "use gear up or gear down":
        if tool.identifier.startswith("d430p"):
            return "up"
        if tool.identifier.startswith("d431p"):
            return "down"
    return None
