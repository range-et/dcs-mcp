def radar_spec_for_aircraft(aircraft: str) -> RadarHardwareSpec:
    ac = aircraft.strip()
    fa18 = RadarHardwareSpec(aircraft_family="FA-18C_hornet", radar_name="AN/APG-73", gimbal_az_deg=70.0, gimbal_el_up_deg=60.0, gimbal_el_down_deg=60.0, max_bvr_nm=80.0, max_rear_nm=45.0, range_scales_nm=(5, 10, 20, 40, 80, 160), has_tws=True, tws_max_tracks=10, tws_az_bar_pairs=((80, 2), (40, 4), (20, 6)), has_hmd=True, hacq_range_nm=10.0, lhacq_range_nm=40.0, acm_max_range_nm=10.0, acm_vert_el_min_deg=-13.0, acm_vert_el_max_deg=46.0, acm_vert_range_nm=5.0)
    f14 = RadarHardwareSpec(aircraft_family="F-14B", radar_name="AN/AWG-9", gimbal_az_deg=65.0, gimbal_el_up_deg=65.0, gimbal_el_down_deg=65.0, max_bvr_nm=90.0, max_rear_nm=60.0, range_scales_nm=(25, 50, 100, 200, 400), has_tws=True, tws_max_tracks=6, tws_az_bar_pairs=((80, 2), (40, 4)), has_hmd=False, acm_max_range_nm=15.0, acm_vert_el_min_deg=-15.0, acm_vert_el_max_deg=55.0, acm_vert_range_nm=5.0, has_pulse_notch_mode=True, pulse_stt_max_nm=50.0)
    f16 = RadarHardwareSpec(aircraft_family="F-16C_50", radar_name="AN/APG-68(V)5", gimbal_az_deg=60.0, gimbal_el_up_deg=60.0, gimbal_el_down_deg=60.0, max_bvr_nm=80.0, max_rear_nm=45.0, range_scales_nm=(5, 10, 20, 40, 80, 160), has_tws=True, tws_max_tracks=10, tws_az_bar_pairs=((120, 2), (60, 4), (50, 3), (20, 4)), has_hmd=True, hacq_range_nm=10.0, acm_max_range_nm=20.0, acm_vert_el_min_deg=-7.0, acm_vert_el_max_deg=53.0, acm_vert_range_nm=10.0)
    f5 = RadarHardwareSpec(aircraft_family="F-5E-3", radar_name="AN/APQ-159", gimbal_az_deg=45.0, gimbal_el_up_deg=25.0, gimbal_el_down_deg=25.0, max_bvr_nm=20.0, max_rear_nm=15.0, range_scales_nm=(5, 10, 20, 40), has_tws=False, tws_max_tracks=0, tws_az_bar_pairs=(), has_hmd=False, acm_max_range_nm=5.0, acm_vert_el_min_deg=-5.5, acm_vert_el_max_deg=5.5, acm_vert_range_nm=5.0, wvr_only=True)
    f15 = RadarHardwareSpec(aircraft_family="F-15C", radar_name="AN/APG-63(V)1", gimbal_az_deg=60.0, gimbal_el_up_deg=60.0, gimbal_el_down_deg=60.0, max_bvr_nm=80.0, max_rear_nm=45.0, range_scales_nm=(10, 20, 40, 80, 160), has_tws=True, tws_max_tracks=8, tws_az_bar_pairs=((120, 4), (60, 4)), has_hmd=False, acm_max_range_nm=10.0, acm_vert_el_min_deg=-2.0, acm_vert_el_max_deg=55.0, acm_vert_range_nm=10.0)
    su27 = RadarHardwareSpec(aircraft_family="Su-27", radar_name="N001 Mech", gimbal_az_deg=60.0, gimbal_el_up_deg=60.0, gimbal_el_down_deg=60.0, max_bvr_nm=54.0, max_rear_nm=27.0, range_scales_nm=(10, 20, 40, 80, 160), has_tws=True, tws_max_tracks=10, tws_az_bar_pairs=((60, 4),), has_hmd=True, hacq_range_nm=5.4, acm_max_range_nm=5.4, acm_vert_el_min_deg=-10.0, acm_vert_el_max_deg=50.0, acm_vert_range_nm=5.4, discrete_az_zones=True, requires_single_prf_for_tws=True)
    mig29 = RadarHardwareSpec(aircraft_family="MiG-29", radar_name="N019 Rubin", gimbal_az_deg=67.0, gimbal_el_up_deg=60.0, gimbal_el_down_deg=38.0, max_bvr_nm=38.0, max_rear_nm=19.0, range_scales_nm=(10, 20, 40, 80), has_tws=True, tws_max_tracks=2 if ac == "MiG-29S" else 10, tws_az_bar_pairs=((60, 4),), has_hmd=True, hacq_range_nm=5.4, acm_max_range_nm=5.4, acm_vert_el_min_deg=-10.0, acm_vert_el_max_deg=50.0, acm_vert_range_nm=5.4, discrete_az_zones=True, requires_single_prf_for_tws=True)
    return {
        "FA-18C_hornet": fa18,
        "F-14B": f14,
        "F-14A-135-GR": f14,
        "F-14A-135-GR-Early": f14,
        "F-14BU": f14,
        "F-16C_50": f16,
        "F-5E-3": f5,
        "F-5E-3_FC": f5,
        "F-15C": f15,
        "F-22A": f15,
        "Su-27": su27,
        "Su-33": su27,
        "J-11A": su27,
        "MiG-29A": mig29,
        "MiG-29G": mig29,
        "MiG-29S": mig29,
    }.get(ac, RadarHardwareSpec())
