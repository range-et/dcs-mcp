def tactical_brief(profile: Path, mode: str) -> dict[str, Any]:
    if mode not in ('picture', 'divert'):
        raise ValueError('mode must be picture or divert.')
    snap = tactical.fetch_tactical_snapshot(profile)
    obs = flight_observation.snapshot(profile).get('fields', {})
    own_x = float(obs.get('self.Position.x', 0.0) or 0.0)
    own_z = float(obs.get('self.Position.z', 0.0) or 0.0)
    own_hdg = float(obs.get('self.Heading', 0.0) or 0.0) * 57.2957795 % 360.0
    if mode == 'picture':
        summary = format_gci_picture(snap.contacts, snap.own_coalition, own_x, own_z, own_hdg)
        return {'mode': 'picture', 'session': snap.session, 'contacts': len(snap.contacts), 'summary': summary}
    aircraft = str(obs.get('self.Name', '') or '')
    fuel_kg = normalize_fuel_kg(obs.get('engine.fuel_internal'), aircraft)
    info = nearest_friendly_divert(snap.airbases, own_x, own_z, own_hdg, fuel_kg=fuel_kg)
    if info is None:
        return {'mode': 'divert', 'session': snap.session, 'divert': None, 'summary': 'No friendly airbases reported in current tactical snapshot.'}
    summary = f"Nearest friendly: {info['airbase']} — bearing {info['bearing_deg']}°, {info['range_nm']} NM ({info['turn']}), fuel needed ~{info['fuel_needed_kg']} kg."
    return {'mode': 'divert', 'session': snap.session, 'divert': info, 'summary': summary}
