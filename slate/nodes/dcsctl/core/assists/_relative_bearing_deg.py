def _relative_bearing_deg(
    bearing_deg: float | None,
    bearing_frame: Literal["relative", "compass"],
    heading_deg: float | None,
) -> float | None:
    if bearing_deg is None:
        return None
    if bearing_frame == "compass":
        if heading_deg is None:
            return None
        return ((bearing_deg - heading_deg + 540.0) % 360.0) - 180.0
    return ((bearing_deg + 180.0) % 360.0) - 180.0
