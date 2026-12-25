def observe(self) -> dict[str, Any]:
    return self._route(flight_observation.snapshot(self.profile))
