def send_radio(
    settings: ChatSettings,
    steps: str,
    stop: threading.Event,
    station: str = "",
    frequency_mhz: float | None = None,
    radio: str = "",
) -> str:
    if stop.is_set():
        raise InterruptedError('Command cancelled.')
    if not settings.commands_enabled:
        raise InvalidInputError('Enable cockpit commands in Settings first.')
    ids = () if steps.strip().lower() in ('tune', 'tune_only') else parse_radio_sequence(steps)
    profile = Path(settings.dcs_dir)
    state = dcs_tools.identity(profile)
    return native_commands.execute_smart_radio(
        settings, steps, ids, stop,
        expected_session=state['session'],
        aircraft=state['aircraft'],
        station=station,
        frequency_mhz=frequency_mhz,
        radio=radio
    )
