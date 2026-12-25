def _ops_tool(
    store: ChatStore,
    settings: Any,
    name: str,
    arguments: dict[str, Any],
    stop: threading.Event,
    chat_id: str = "assistant",
) -> tuple[str | None, dict[str, Any] | None]:
    if name == "send_radio_menu":
        steps = arguments.get("steps")
        if not isinstance(steps, str) or not steps.strip():
            raise ValueError("send_radio_menu requires a steps string.")
        return cockpit_ops.send_radio(settings, steps, stop), {}
    if name == "trigger_view":
        vname = arguments.get("name")
        if not isinstance(vname, str) or not vname.strip():
            raise ValueError("trigger_view requires a view name string.")
        return cockpit_ops.send_view(settings, vname, stop), {}
    if name == "command_jester":
        action = arguments.get("action")
        if not isinstance(action, str) or not action.strip():
            raise ValueError("command_jester requires an action string.")
        return cockpit_ops.send_jester(settings, action, stop), {}
    if name == "confirm_pending_action":
        return cockpit_ops.confirm_destructive(settings, chat_id, stop), {}
    if name == "build_scenario":
        ac = arguments.get("aircraft")
        if not isinstance(ac, str) or not ac.strip():
            raise ValueError("build_scenario requires an aircraft string.")
        res = cockpit_ops.build_scenario(
            Path(settings.dcs_dir),
            ac,
            airfield=str(arguments.get("airfield", "vaziani")),
            start_mode=str(arguments.get("start_mode", "cold")),
            time_of_day=str(arguments.get("time_of_day", "sunset")),
            bandit_aircraft=str(arguments.get("bandit_aircraft", "")),
            bandit_count=int(arguments.get("bandit_count", 1)),
            include_awacs=bool(arguments.get("include_awacs", True)),
            include_tanker=bool(arguments.get("include_tanker", False)),
        )
        return None, res
    return None, None
