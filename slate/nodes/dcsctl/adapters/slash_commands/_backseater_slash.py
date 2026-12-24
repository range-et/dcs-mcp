def _backseater_slash(profile: Path, aircraft: str, head: str, tail: str, *, chat_key: tuple[str, str] = ("", ""), session: str = "") -> str | None:  # noqa: PLR0913
    if head == "coach":
        return _coach_slash(profile, chat_key, aircraft, session, tail)
    if head in ("where", "highlight"):
        if not tail:
            return "Usage: /where <switch name> (e.g. /where battery switch)"
        switches = highlight.load_aircraft_clickable(Path(runtime.find_install().path), aircraft)
        if not switches:
            return f"{aircraft} has no clickable 3D switches; try /bindings {tail}."
        matches = find_clickable_switch(switches, tail, limit=1)
        if not matches:
            return f"No 3D switch matching '{tail}' in {aircraft}."
        sw = matches[0]
        highlight.send_highlight(profile, 1, sw.element_name)
        return f"Boxed {sw.hint} ({sw.element_name}) in 3D cockpit. Use /unhighlight to clear."
    if head == "unhighlight":
        highlight.clear_highlight(profile, 1)
        return "Cleared 3D cockpit highlight."
    if head not in ("picture", "divert"):
        return None
    snap = tactical.fetch_tactical_snapshot(profile)
    obs = flight_observation.snapshot(profile).get("fields", {})
    own_x = float(obs.get("self.Position.x", 0.0) or 0.0)
    own_z = float(obs.get("self.Position.z", 0.0) or 0.0)
    own_hdg = float(obs.get("self.Heading", 0.0) or 0.0) * 57.2957795 % 360.0
    if head == "picture":
        return format_gci_picture(snap.contacts, snap.own_coalition, own_x, own_z, own_hdg)
    fuel = obs.get("engine.fuel_internal")
    fuel_kg = float(fuel) if fuel is not None else None
    info = nearest_friendly_divert(snap.airbases, own_x, own_z, own_hdg, fuel_kg=fuel_kg)
    if info is None:
        return "No friendly airbases reported in current tactical snapshot."
    return f"Nearest friendly: {info['airbase']} — bearing {info['bearing_deg']}°, {info['range_nm']} NM ({info['turn']}), fuel needed ~{info['fuel_needed_kg']} kg."
