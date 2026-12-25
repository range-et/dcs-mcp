def awacs_call(profile: Path, mode: str = "bogey_dope") -> dict[str, Any]:
    m = mode.strip().lower().replace("-", "_")
    if m not in _AWACS_MODES:
        raise InvalidInputError(
            f"Unsupported AWACS mode: {mode!r}. Use picture, bogey_dope, declare, bullseye, or divert."
        )
    snap = tactical.fetch_tactical_snapshot(profile)
    obs = flight_observation.snapshot(profile).get("fields", {})
    own_x = float(obs.get("self.Position.x", 0.0) or 0.0)
    own_z = float(obs.get("self.Position.z", 0.0) or 0.0)
    own_hdg = float(obs.get("self.Heading", 0.0) or 0.0) * 57.2957795 % 360.0
    aircraft = str(obs.get("self.Name", "") or "")
    fuel_kg = normalize_fuel_kg(obs.get("engine.fuel_internal"), aircraft)
    summary = format_awacs_call(
        m, snap.contacts, snap.airbases, snap.own_coalition, own_x, own_z, own_hdg, fuel_kg=fuel_kg
    )
    return {"mode": m, "session": snap.session, "contacts": len(snap.contacts), "summary": summary}
