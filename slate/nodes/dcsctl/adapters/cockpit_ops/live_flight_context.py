def live_flight_context(profile: Path) -> str:
    ctx, _assessment = world_state.live_world_context(profile, allow_tactical_refresh=True)
    return ctx
