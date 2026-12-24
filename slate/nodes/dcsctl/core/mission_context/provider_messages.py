def provider_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    sim_prefixes = (
        "flight.engine.RPM",
        "flight.self.Position.",
        "flight.self.Heading",
        "flight.tas_mps",
    )
    for index, message in enumerate(messages):
        if message.get("role") != "tool":
            result.append(message)
            continue
        value = json.loads(message["content"])
        if isinstance(value, dict):
            if "simulator" in value:
                value["simulator"] = {
                    k: v
                    for k, v in value["simulator"].items()
                    if k in ("aircraft", "session", "paused", "model_time")
                    or k.startswith(sim_prefixes)
                }
            observation = value.get("observation", value)
            if isinstance(observation, dict) and "fields" in observation:
                _compact_observation(observation, index < len(messages) - 16)
        result.append({**message, "content": json.dumps(value)})
    return result
