def parse_dcs_flight_context(
    status: dict[str, str],
    cockpit_notes: tuple[str, ...] = (),
) -> tuple[FlightContext, ThreatState]:
    return parse_dcs_flight_state(status, cockpit_notes), parse_dcs_threat_state(status)
