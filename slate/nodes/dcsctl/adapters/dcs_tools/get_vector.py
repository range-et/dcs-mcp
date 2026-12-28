def get_vector(profile: Path, target: str = "bandit") -> dict[str, Any]:
    try:
        snap = tactical.fetch_tactical_snapshot(profile)
        obs = flight_observation.snapshot(profile).get("fields", {})
    except (DcsctlError, OSError):
        bms = sim_registry.load_plugin("bms")
        vec_fn = getattr(bms, "active_vector", None)
        if callable(vec_fn):
            bms_vec = vec_fn(target)
            if isinstance(bms_vec, dict) and bms_vec.get("found"):
                return {**bms_vec, "session": "bms-3d", "sim": "bms"}
        raise
    own_x = float(obs.get("self.Position.x", 0.0) or 0.0)
    own_z = float(obs.get("self.Position.z", 0.0) or 0.0)
    own_hdg = float(obs.get("self.Heading", 0.0) or 0.0) * 57.2957795 % 360.0
    raw_alt = obs.get("altitude_msl_m") if obs.get("altitude_msl_m") is not None else obs.get("altitude_agl_m")
    own_alt = float(raw_alt) * 3.28084 if raw_alt is not None else None
    raw_ias = obs.get("ias_mps")
    ias_kt = float(raw_ias) * 1.943844 if raw_ias is not None else None
    vec = compute_vector(snap, target, own_x, own_z, own_hdg, own_alt, ias_kt)
    return {**vec, "session": snap.session, "sim": "dcs", "waypoints": [w.name for w in snap.waypoints]}
