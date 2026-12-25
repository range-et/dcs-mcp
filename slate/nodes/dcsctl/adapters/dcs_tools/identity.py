def identity(profile: Path) -> dict[str, str]:
    state = bridge_status(profile)
    if time.time() - status_mtime_ns(profile) / 1e9 > 3:
        raise InvalidInputError("Simulator status is stale. Start DCS or wait for the bridge.")
    if not state.get("aircraft") or not state.get("session"):
        raise InvalidInputError("Enter a cockpit before browsing aircraft commands or telemetry.")
    return state
