def fetch_tactical_snapshot(profile: Path) -> TacticalSnapshot:
    before = runtime.bridge_status(profile)
    expected_session = before.get("session", "")
    seq = runtime.send_request(profile, "tactical", expected_session=expected_session or None)
    ready = runtime.wait_for(
        lambda: int(runtime.bridge_status(profile).get("request_seq", "0") or "0") >= seq,
        timeout=3.0,
        interval=0.1,
    )
    if not ready:
        raise DcsctlError("Timed out waiting for DCS tactical snapshot.")
    after = runtime.bridge_status(profile)
    if after.get("last") != "tactical ready":
        raise DcsctlError(f"Tactical snapshot rejected by hook: {after.get('last', 'unknown')}")
    path = profile / "dcsctl" / "tactical.tsv"
    if not path.is_file():
        raise DcsctlError("Tactical snapshot was not written by the DCS hook.")
    raw = path.read_bytes()[:MAX_TACTICAL_BYTES].decode("utf-8", errors="replace")
    snap = parse_tactical_tsv(raw)
    if expected_session and snap.session != expected_session:
        raise DcsctlError("Stale tactical snapshot from a previous DCS session.")
    return snap
