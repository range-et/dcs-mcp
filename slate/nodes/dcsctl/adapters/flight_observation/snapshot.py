def snapshot(profile: Path) -> dict[str, Any]:
    state = dcs_tools.identity(profile)
    fields: dict[str, Any] = {}
    for key, raw in state.items():
        if not key.startswith("flight."):
            continue
        if raw in ("true", "false"):
            value: Any = raw == "true"
        else:
            try:
                value = float(raw)
            except ValueError:
                value = raw
            if isinstance(value, float) and not math.isfinite(value):
                raise InvalidInputError("Non-finite flight observation.")
        fields[key.removeprefix("flight.")] = value
    if "sample_model_time_s" not in fields:
        raise InvalidInputError(
            "Flight observations unavailable; install the current hook and enter DCS."
        )
    return {
        "aircraft": state["aircraft"],
        "session": state["session"],
        "paused": state.get("paused") == "true",
        "source": "DCS exposed ownship Export API via dcsctl GUI hook",
        "fields": fields,
        "navigation_targets": navigation_targets(fields),
        "caveats": [
            "FC3 startup trials validated RPM, temperature and fuel mass. Other engine "
            "exports (FuelConsumption, HydraulicPressure, EngineStart) can be placeholder "
            "zeros; do not infer stopped engines from these fields. Stationary idle is normal."
        ],
        "units": UNITS,
    }
