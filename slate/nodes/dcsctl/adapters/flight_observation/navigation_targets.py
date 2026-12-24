def navigation_targets(fields: dict[str, Any]) -> list[dict[str, Any]]:
    """Geometry only, not steering, target selection or a controller."""
    required = ("self.Position.x", "self.Position.z", "self.Heading")
    if any(not isinstance(fields.get(k), (int, float)) for k in required):
        return []
    x, z, heading = (fields[k] for k in required)
    targets = []
    for key, tx in fields.items():
        match = re.fullmatch(r"route\.route\.(\d+)\.world_point\.x", key)
        if not match:
            continue
        prefix = key.removesuffix("x")
        tz = fields.get(prefix + "z")
        if not isinstance(tx, (int, float)) or not isinstance(tz, (int, float)):
            continue
        bearing = math.degrees(math.atan2(tz - z, tx - x)) % 360
        targets.append(
            {
                "export_number": int(match[1]),
                "x": tx,
                "z": tz,
                "altitude_msl_m": fields.get(prefix + "y"),
                "distance_m": math.hypot(tx - x, tz - z),
                "bearing_deg": bearing,
                "heading_error_deg": (bearing - math.degrees(heading) + 180) % 360 - 180,
            }
        )
    return sorted(targets, key=lambda item: item["export_number"])
