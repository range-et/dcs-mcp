def live_flight_context(profile: Path) -> str:
    status = dcs_runtime.fresh_bridge_status(profile, 5.0)
    if not status or not status.get('aircraft') or not status.get('session'):
        return ''
    ctx, threat = parse_dcs_flight_context(status)
    tac_note = ''
    tpath = profile / 'dcsctl' / 'tactical.tsv'
    if tpath.is_file():
        try:
            snap = parse_tactical_tsv(tpath.read_bytes()[:262144].decode('utf-8', errors='replace'))
            raw_mt = status.get('model_time', '')
            fresh_tac = (abs(float(raw_mt) - snap.model_time_s) <= 30.0) if raw_mt else True
            if snap.session == ctx.session and fresh_tac:
                raw_x = status.get('flight.self.Position.x', '')
                raw_z = status.get('flight.self.Position.z', '')
                raw_h = status.get('flight.self.Heading', '')
                if raw_x and raw_z and raw_h:
                    ox, oz, oh = float(raw_x), float(raw_z), (float(raw_h) * 57.2957795) % 360.0
                    if all(math.isfinite(v) for v in (ox, oz, oh)):
                        pic = format_gci_picture(snap.contacts, snap.own_coalition, ox, oz, oh)
                        div = nearest_friendly_divert(snap.airbases, ox, oz, oh)
                        dtxt = f" Nearest friendly: {div['airbase']} ({float(str(div['range_nm'])):.1f} nm, brg {round(float(str(div['bearing_deg']))):03d})." if div else ''
                        tac_note = f'{pic}{dtxt}'
        except (core_errors.DcsctlError, OSError, ValueError):
            tac_note = ''
    return format_flight_context(ctx, threat, tac_note)
