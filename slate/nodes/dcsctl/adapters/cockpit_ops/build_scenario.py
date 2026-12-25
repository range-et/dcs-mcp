def build_scenario(  # noqa: PLR0913, PLR0917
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
) -> dict[str, Any]:
    if not str(profile).strip() or profile == Path("."):
        raise InvalidInputError("Configure the DCS profile in Settings first.")
    norm_ac = dcs_tools.normalize_aircraft(aircraft)
    norm_bandit = dcs_tools.normalize_aircraft(bandit_aircraft) if bandit_aircraft.strip() else ""
    try:
        spec = ScenarioSpec.model_validate(
            {
                "aircraft": norm_ac,
                "airfield": airfield.strip().lower(),
                "start_mode": start_mode.strip().lower(),
                "time_of_day": time_of_day.strip().lower(),
                "bandit_aircraft": norm_bandit,
                "bandit_count": bandit_count,
                "bandit_distance_nm": bandit_distance_nm,
                "bandit_altitude_ft": bandit_altitude_ft,
                "include_awacs": include_awacs,
                "include_tanker": include_tanker,
            }
        )
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from None
    installed = _installed_aircraft(profile)
    target = write_scenario_miz(
        spec,
        profile / "Missions" / "Joker",
        filename,
        overwrite=overwrite,
        installed_aircraft=installed,
    )
    return {
        "path": str(target),
        "aircraft": spec.aircraft,
        "airfield": spec.airfield,
        "start_mode": spec.start_mode,
        "time_of_day": spec.time_of_day,
        "bandit_aircraft": spec.bandit_aircraft,
        "bandit_count": spec.bandit_count if spec.bandit_aircraft else 0,
        "include_awacs": spec.include_awacs,
        "include_tanker": spec.include_tanker,
    }
