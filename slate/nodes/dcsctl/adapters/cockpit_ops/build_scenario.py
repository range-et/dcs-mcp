def build_scenario(
    profile: Path,
    aircraft: str,
    airfield: str = "vaziani",
    start_mode: str = "cold",
    time_of_day: str = "sunset",
    bandit_aircraft: str = "",
    bandit_count: int = 1,
    bandit_distance_nm: float = 35.0,
    bandit_altitude_ft: float = 18000.0,
    include_awacs: bool = True,
    include_tanker: bool = False,
    filename: str = "",
    overwrite: bool = False,
    *,
    weather: str = "clear",
    situation: str = "",
    use_carrier: bool = False,
    weapons_mode: str = "default",
    seed: int | None = None,
) -> dict[str, Any]:
    if not str(profile).strip() or profile == Path("."):
        raise InvalidInputError("Configure the DCS profile in Settings first.")
    sit = situation.strip().lower()
    if seed is not None or sit in ("random", "any") or (sit and sit != "free_flight"):
        spec = random_scenario_flow(aircraft, 42 if seed is None else seed, sit or "any")
    else:
        norm_ac = dcs_tools.normalize_aircraft(aircraft)
        nb = dcs_tools.normalize_aircraft(bandit_aircraft) if bandit_aircraft.strip() else ""
        payload = {
            "aircraft": norm_ac, "airfield": airfield.strip().lower(),
            "start_mode": start_mode.strip().lower(), "time_of_day": time_of_day.strip().lower(),
            "weather": weather.strip().lower(), "use_carrier": use_carrier,
            "weapons_mode": weapons_mode.strip().lower(), "bandit_aircraft": nb,
            "bandit_count": bandit_count, "bandit_distance_nm": bandit_distance_nm,
            "bandit_altitude_ft": bandit_altitude_ft, "include_awacs": include_awacs,
            "include_tanker": include_tanker
        }
        try:
            spec = ScenarioSpec.model_validate(payload)
        except ValueError as exc:
            raise InvalidInputError(str(exc)) from None
    target = write_scenario_miz(
        spec, profile / "Missions" / "Joker", filename,
        overwrite=overwrite, installed_aircraft=_installed_aircraft(profile)
    )
    return {
        "path": str(target), "aircraft": spec.aircraft, "airfield": spec.airfield,
        "start_mode": spec.start_mode, "time_of_day": spec.time_of_day,
        "weather": spec.weather, "situation": spec.situation,
        "use_carrier": spec.use_carrier, "bandit_aircraft": spec.bandit_aircraft,
        "bandit_count": spec.bandit_count if spec.bandit_aircraft else 0,
        "include_awacs": spec.include_awacs, "include_tanker": spec.include_tanker
    }
