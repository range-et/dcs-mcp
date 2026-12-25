def _compact_observation(observation: dict[str, Any], historical: bool) -> None:
    fields = observation["fields"]
    if historical:
        observation.clear()
        observation["historical_sample"] = {
            k: v
            for k, v in fields.items()
            if k.startswith(("self.Position.", "engine.RPM"))
            or k in ("sample_model_time_s", "altitude_msl_m", "ias_mps")
        }
        return
    observation["fields"] = {
        k: v for k, v in fields.items() if k.startswith(RECENT_PREFIXES) or k in RECENT_KEYS
    }
