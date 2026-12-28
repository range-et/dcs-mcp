def tactical_brief(profile: Path, mode: str, *, enabled_sims: tuple[str, ...] = ('dcs', 'bms', 'nuclear_option')) -> dict[str, Any]:
    if mode not in ('picture', 'divert'):
        raise ValueError('mode must be picture or divert.')
    loaded = None
    err: Exception | None = None
    if 'dcs' in enabled_sims:
        try:
            loaded = _dcs_tactical_ownship(profile)
        except (DcsctlError, OSError) as exc:
            err = exc
    if loaded is None:
        if mode == 'picture' and 'bms' in enabled_sims:
            bms = sim_registry.load_plugin('bms')
            rwr = getattr(bms, 'rwr_picture', None)
            pic = str(rwr() or '') if callable(rwr) else ''
            rwr_c = getattr(bms, 'rwr_count', None)
            cnt = int(rwr_c()) if callable(rwr_c) else (0 if 'rwr clear' in pic.lower() else len([p for p in pic.split(';') if p.strip()]))
            if pic:
                return {'mode': 'picture', 'session': 'bms-3d', 'contacts': cnt, 'summary': f'Falcon BMS RWR: {pic}'}
        if err is not None:
            raise err
        raise DcsctlError('No active simulator session is available for tactical picture.')
    snap, obs, own_x, own_z, own_hdg = loaded
    if mode == 'picture':
        summary = format_gci_picture(snap.contacts, snap.own_coalition, own_x, own_z, own_hdg)
        return {'mode': 'picture', 'session': snap.session, 'contacts': len(snap.contacts), 'summary': summary}
    aircraft = str(obs.get('self.Name', '') or '')
    info = tactical_divert_flow(snap.airbases, own_x, own_z, own_hdg, obs.get('engine.fuel_internal'), aircraft)
    if info is None:
        return {'mode': 'divert', 'session': snap.session, 'divert': None, 'summary': 'No friendly airbases reported in current tactical snapshot.'}
    summary = f"Nearest friendly: {info['airbase']} — bearing {info['bearing_deg']}°, {info['range_nm']} NM ({info['turn']}), fuel needed ~{info['fuel_needed_kg']} kg."
    return {'mode': 'divert', 'session': snap.session, 'divert': info, 'summary': summary}
