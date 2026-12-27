def _format_carrier_deck(status: dict[str, str]) -> str:
    cname = status.get('flight.carrier.name', '').strip()
    if not cname:
        return ''
    nums = _parse_finite_floats(status, ('flight.carrier.distance_m', 'flight.carrier.rel_fwd_m', 'flight.carrier.rel_right_m', 'flight.carrier.heading_deg', 'flight.carrier.speed_mps'))
    parts = [cname]
    if 'flight.carrier.distance_m' in nums:
        parts.append(f'dist {round(nums["flight.carrier.distance_m"])}m')
    if 'flight.carrier.rel_fwd_m' in nums and 'flight.carrier.rel_right_m' in nums:
        parts.append(f'fwd {nums["flight.carrier.rel_fwd_m"]:+.0f}m/right {nums["flight.carrier.rel_right_m"]:+.0f}m')
    if 'flight.carrier.heading_deg' in nums:
        parts.append(f'HDG {round(nums["flight.carrier.heading_deg"]) % 360:03d}')
    if 'flight.carrier.speed_mps' in nums:
        parts.append(f'{round(nums["flight.carrier.speed_mps"] * 1.943844)} kt')
    return ', '.join(parts)
