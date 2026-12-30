def ray_angle_deg(
    origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float],
    target: tuple[float, float, float],
) -> float:
    tx = target[0] - origin[0]
    ty = target[1] - origin[1]
    tz = target[2] - origin[2]
    r_len = math.hypot(ray_dir[0], ray_dir[1], ray_dir[2])
    t_len = math.hypot(tx, ty, tz)
    if r_len <= 1e-12 or t_len <= 1e-12:
        return 180.0
    dot_product = ray_dir[0] * tx + ray_dir[1] * ty + ray_dir[2] * tz
    cos_a = dot_product / (r_len * t_len)
    cos_a = max(-1.0, min(1.0, cos_a))
    return math.degrees(math.acos(cos_a))
