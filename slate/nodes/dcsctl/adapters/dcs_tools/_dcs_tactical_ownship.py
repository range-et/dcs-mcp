def _dcs_tactical_ownship(profile: Path) -> tuple[Any, dict[str, Any], float, float, float]:
    snap = tactical.fetch_tactical_snapshot(profile)
    flight = flight_observation.snapshot(profile)
    fl_sess = flight.get('session')
    if fl_sess and fl_sess != snap.session:
        raise InvalidInputError('Flight session changed during tactical query; retry.')
    obs = flight.get('fields', {})
    raw_x, raw_z, raw_hdg = obs.get('self.Position.x'), obs.get('self.Position.z'), obs.get('self.Heading')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in (raw_x, raw_z, raw_hdg)):
        raise InvalidInputError('Ownship position and heading unavailable.')
    return snap, obs, float(raw_x), float(raw_z), (float(raw_hdg) * 57.2957795) % 360.0
