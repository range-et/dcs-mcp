def _record_flight(
    tools: mission_tools.MissionTools, recorder: Recorder, done: threading.Event
) -> None:
    last: tuple[str, Any] | None = None
    while not done.wait(0.5):
        if recorder.path.with_suffix(".cancel").exists():
            tools.stop.set()
        try:
            observed = flight_observation.snapshot(tools.profile)
            identity = (observed["session"], observed["fields"]["sample_model_time_s"])
            if identity != last:
                recorder.append("telemetry", observed)
                last = identity
        except (DcsctlError, OSError, ValueError):
            # The next successful observation's timestamp makes collection gaps explicit.
            last = None
