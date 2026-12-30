def pick_gazed_switch(  # noqa: PLR0913, PLR0917
    local_eye: tuple[float, float, float],
    local_dir: tuple[float, float, float],
    switches: tuple[SwitchGazeTarget, ...],
    current_connector: str = "",
    gesture_locked: bool = False,
    acquire_deg: float = 3.0,
    release_deg: float = 4.5,
    switch_margin_deg: float = 0.8,
    gesture_break_deg: float = 12.0,
) -> SwitchGazeTarget | None:
    if not switches:
        return None
    best_sw = switches[0]
    best_ang = ray_angle_deg(local_eye, local_dir, (best_sw.cx, best_sw.cy, best_sw.cz))
    cur_sw: SwitchGazeTarget | None = None
    cur_ang = float("inf")
    for sw in switches:
        ang = ray_angle_deg(local_eye, local_dir, (sw.cx, sw.cy, sw.cz))
        if ang < best_ang:
            best_ang = ang
            best_sw = sw
        if current_connector and sw.connector == current_connector:
            cur_sw = sw
            cur_ang = ang
    if cur_sw is not None and gesture_locked and cur_ang <= gesture_break_deg:
        return cur_sw.model_copy(update={"look_deg": cur_ang})
    if cur_sw is not None and not gesture_locked and cur_ang <= release_deg:
        if best_ang < acquire_deg and (cur_ang - best_ang) >= switch_margin_deg:
            return best_sw.model_copy(update={"look_deg": best_ang})
        return cur_sw.model_copy(update={"look_deg": cur_ang})
    if best_ang <= acquire_deg:
        return best_sw.model_copy(update={"look_deg": best_ang})
    return None
