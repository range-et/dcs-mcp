def _jester_tools(aircraft: str) -> list[Tool]:
    if aircraft not in native_commands.F14:
        return []
    tools: list[Tool] = []
    for binding in native_commands.jester_catalogue(aircraft):
        schema = json.dumps(
            {
                "type": "number",
                "minimum": 0 if binding.identifier == "10047" else -1,
                "maximum": 1,
                "description": "Heatblur encoded value; specify an explicit value, never guess its meaning.",
            }
        )
        tools.append(
            Tool("jester", binding.identifier, "jester", binding.description, binding.category, schema)
        )
    return tools
