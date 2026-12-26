def _scenario_tool(settings: Any, ac: str, arguments: dict[str, Any]) -> dict[str, Any]:
    dcs_dir = str(settings.dcs_dir).strip()
    if not dcs_dir:
        raise ValueError('Configure the DCS profile in Settings first.')
    raw_seed = arguments.get('seed')
    seed_val = int(raw_seed) if isinstance(raw_seed, int) and not isinstance(raw_seed, bool) else None
    return cockpit_ops.build_scenario(
        Path(dcs_dir), ac,
        airfield=str(arguments.get('airfield', 'vaziani')),
        start_mode=str(arguments.get('start_mode', 'cold')),
        time_of_day=str(arguments.get('time_of_day', 'sunset')),
        bandit_aircraft=str(arguments.get('bandit_aircraft', '')),
        bandit_count=int(arguments.get('bandit_count', 1)),
        include_awacs=bool(arguments.get('include_awacs', True)),
        include_tanker=bool(arguments.get('include_tanker', False)),
        weather=str(arguments.get('weather', 'clear')),
        situation=str(arguments.get('situation', '')),
        use_carrier=bool(arguments.get('use_carrier', False)),
        seed=seed_val
    )
