def project_to_screen(  # noqa: PLR0913, PLR0917
    local_point: tuple[float, float, float],
    local_eye: tuple[float, float, float],
    local_fwd: tuple[float, float, float],
    local_up: tuple[float, float, float],
    local_right: tuple[float, float, float],
    hfov_deg: float,
    width: int,
    height: int,
) -> tuple[float, float] | None:
    if width <= 0 or height <= 0 or hfov_deg <= 0.0 or hfov_deg >= 180.0:
        return None
    dx = local_point[0] - local_eye[0]
    dy = local_point[1] - local_eye[1]
    dz = local_point[2] - local_eye[2]
    depth = dx * local_fwd[0] + dy * local_fwd[1] + dz * local_fwd[2]
    if depth <= 0.01:
        return None
    right = dx * local_right[0] + dy * local_right[1] + dz * local_right[2]
    up = dx * local_up[0] + dy * local_up[1] + dz * local_up[2]
    half_w = width * 0.5
    half_h = height * 0.5
    focal_px = half_w / math.tan(math.radians(hfov_deg * 0.5))
    sx = half_w + (right / depth) * focal_px
    sy = half_h - (up / depth) * focal_px
    if sx < 0.0 or sx > float(width) or sy < 0.0 or sy > float(height):
        return None
    return (sx, sy)
