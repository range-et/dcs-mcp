def _pick_engagement_target(
    ranked: tuple[RadarTargetSpec, ...],
    cone: tuple[RadarTargetSpec, ...],
    radar_state: RadarState,
    intent: RadarIntent,
    last_target_name: str,
) -> tuple[RadarTargetSpec, bool]:
    has_live_lock = bool(radar_state.locked_target_id) or (radar_state.locked_range_nm is not None) or (radar_state.locked_alt_ft is not None)
    def _same_live(t: RadarTargetSpec) -> bool:
        if radar_state.locked_target_id and t.obj_id == radar_state.locked_target_id:
            return True
        if radar_state.locked and radar_state.locked_range_nm is not None:
            return abs(radar_state.locked_range_nm - t.range_nm) <= 2.5 and (radar_state.locked_alt_ft is None or abs(radar_state.locked_alt_ft - t.alt_ft) <= 2500)
        if radar_state.locked and radar_state.locked_alt_ft is not None:
            return abs(radar_state.locked_alt_ft - t.alt_ft) <= 2000
        return False
    def _same(t: RadarTargetSpec) -> bool:
        if has_live_lock:
            return _same_live(t)
        return bool(last_target_name and t.name.lower() == last_target_name.lower())
    gazed = max((t for t in ranked if t.from_gaze), key=lambda t: (t.gaze_score, -t.range_nm), default=None)
    if intent == "gaze" and gazed is not None:
        tgt = gazed
    elif intent == "cycle":
        if gazed is not None and not _same(gazed):
            tgt = gazed
        else:
            pool = cone or ranked
            tgt = next((t for t in pool if not _same(t)), pool[0])
    elif intent == "all_tws":
        tgt = cone[0] if cone else ranked[0]
    else:
        tgt = ranked[0]
    if intent == "gaze":
        already = bool(radar_state.locked and has_live_lock and _same_live(tgt))
    else:
        already = bool(radar_state.locked and _same(tgt))
    return (tgt, already)
