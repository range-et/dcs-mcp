def _mission_reply(store: ChatStore, text: str, stop: threading.Event) -> str:
    command, _, argument = text.removeprefix("/mission ").partition(" ")
    if command == "step":
        return json.dumps(
            mission_tools.MissionTools(store, stop).call("flight_step", json.loads(argument)),
            indent=2,
        )
    mission_actions: dict[str, tuple[str, dict[str, Any]]] = {
        "/flight": ("flight_observe", {}),
        "start": ("mission_start", {"mission": argument}),
        "briefing": ("mission_briefing", {"mission": argument}),
        "stop": ("mission_stop", {}),
        "pause": ("mission_pause", {"paused": True}),
        "resume": ("mission_pause", {"paused": False}),
    }
    name, arguments = mission_actions.get(command, ("", {}))
    if not name:
        return "/mission start|briefing <path>, stop, pause, resume, step <JSON>; /flight"
    return json.dumps(mission_tools.MissionTools(store, stop).call(name, arguments), indent=2)
