def _route(self, observation: dict[str, Any]) -> dict[str, Any]:
    if self.owner_path.exists():
        owner = json.loads(self.owner_path.read_text(encoding="utf-8"))
        return flight_observation.with_mission_route(observation, owner.get("briefing", {}))
    return observation
