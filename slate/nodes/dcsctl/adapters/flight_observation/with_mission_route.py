def with_mission_route(observation: dict[str, Any], briefing: dict[str, Any]) -> dict[str, Any]:
    """Geometry from the launched mission, separate from DCS's selected navigation mode."""
    fields = dict(observation.get("fields", {}))
    targets = []
    for player in briefing.get("players", []):
        if player["unit"].get("type") != observation.get("aircraft"):
            continue
        for point in player["route"]:
            if not all(isinstance(point.get(k), (int, float)) for k in ("x", "y", "alt")):
                continue
            temporary = {k: v for k, v in fields.items() if not k.startswith("route.")}
            temporary.update(
                {
                    "route.route.1.world_point.x": point["x"],
                    "route.route.1.world_point.z": point["y"],
                    "route.route.1.world_point.y": point["alt"],
                }
            )
            metrics = navigation_targets(temporary)
            if metrics:
                metric = metrics[0]
                metric.pop("export_number")
                targets.append(
                    {
                        **metric,
                        "mission_number": point["number"],
                        "type": point.get("type"),
                        "unit": player["unit"].get("name"),
                    }
                )
    return {
        **observation,
        "mission_targets": targets,
        "mission_targets_source": "Player route from launched .miz; not autopilot selection",
    }
