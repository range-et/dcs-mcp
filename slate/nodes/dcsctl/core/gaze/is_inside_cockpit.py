def is_inside_cockpit(
    pose: CameraPose,
    cockpit_local_xyz: tuple[float, float, float],
    max_dist_m: float = 5.0,
) -> bool:
    local_eye, _, _, _ = world_to_cockpit_local(pose)
    return math.hypot(
        local_eye[0] - cockpit_local_xyz[0],
        local_eye[1] - cockpit_local_xyz[1],
        local_eye[2] - cockpit_local_xyz[2],
    ) <= max_dist_m
