def summarize_mission_lua(
    spec: ScenarioSpec, mission_lua: str
) -> dict[str, object]:
    return {
        'aircraft': spec.aircraft,
        'situation': spec.situation,
        'start_mode': spec.start_mode,
        'weather': spec.weather,
        'time_of_day': spec.time_of_day,
        'use_carrier': spec.use_carrier,
        'has_player': spec.aircraft in mission_lua,
        'has_carrier': ('Stennis' in mission_lua or 'KUZNECOW' in mission_lua)
    }
