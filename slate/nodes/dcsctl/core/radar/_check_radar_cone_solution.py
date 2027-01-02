def _check_radar_cone_solution(tgt: RadarTargetSpec, hw: RadarHardwareSpec) -> tuple[bool, str, str]:
    if not tgt.in_az_cone:
        tdir = "right" if tgt.rel_deg > 0 else "left"
        turn = f"Outside +/-{int(hw.gimbal_az_deg)} deg azimuth cone ({abs(tgt.rel_deg)} deg {tdir}): turn {tdir} to heading {tgt.bearing_deg:03d}."
        return False, turn, f"NO SOLUTION ({hw.radar_name}): {tgt.unit_type} {turn}"
    if not tgt.in_el_cone:
        pdir = "up" if tgt.elev_deg > 0 else "down"
        turn = f"Outside +{int(hw.gimbal_el_up_deg)}/-{int(hw.gimbal_el_down_deg)} deg elevation cone ({tgt.elev_deg:+.1f} deg): pitch {pdir} or adjust altitude."
        return False, turn, f"NO SOLUTION ({hw.radar_name}): {tgt.unit_type} {turn}"
    if not tgt.in_radar_range:
        rng_cap = hw.max_rear_nm if tgt.aspect == "DRAGGING" else hw.max_bvr_nm
        turn = f"Outside {int(rng_cap)} NM radar range ({tgt.range_nm:.1f} NM): fly heading {tgt.bearing_deg:03d} to close."
        return False, turn, f"NO SOLUTION ({hw.radar_name}): {tgt.unit_type} {turn}"
    return True, "", ""
