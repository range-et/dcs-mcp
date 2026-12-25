def awacs_call(profile: Path, mode: str = 'bogey_dope') -> dict[str, Any]:
    m = mode.strip().lower().replace('-', '_')
    if m not in _AWACS_MODES:
        raise InvalidInputError(f'Unsupported AWACS mode: {mode!r}. Use picture, bogey_dope, declare, bullseye, or divert.')
    snap = tactical.fetch_tactical_snapshot(profile)
    flight = flight_observation.snapshot(profile)
    if flight.get('session') != snap.session:
        raise InvalidInputError('Flight session changed during AWACS query; retry.')
    obs = flight.get('fields', {})
    raw_x = obs.get('self.Position.x')
    raw_z = obs.get('self.Position.z')
    raw_hdg = obs.get('self.Heading')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in (raw_x, raw_z, raw_hdg)):
        raise InvalidInputError('Ownship position and heading unavailable for AWACS call.')
    own_x = float(raw_x)
    own_z = float(raw_z)
    own_hdg = float(raw_hdg) * 57.2957795 % 360.0
    aircraft = str(obs.get('self.Name', '') or '')
    fuel_kg = normalize_fuel_kg(obs.get('engine.fuel_internal'), aircraft)
    summary = format_awacs_call(
        m, snap.contacts, snap.airbases, snap.own_coalition,
        own_x, own_z, own_hdg,
        bullseye_x=snap.bullseye_x, bullseye_z=snap.bullseye_z, fuel_kg=fuel_kg
    )
    return {'mode': m, 'session': snap.session, 'contacts': len(snap.contacts), 'summary': summary}
