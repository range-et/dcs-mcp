# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Chuck's Guide per-module auto-radar solver, RadarState, and targeting tools."""

from __future__ import annotations

import threading
import types
from pathlib import Path
from typing import Any, cast

import pytest

from dcsctl.adapters import (
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    native_commands,
    sim_assistant,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.assists import auto_radar, combat_profiles
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.radar import (
    RadarState,
    format_radar_state,
    parse_indicators_radar_state,
    radar_spec_for_aircraft,
    score_radar_target,
    solve_radar_engagement,
)
from dcsctl.core.tactical import TacticalContact, TacticalSnapshot


def test_chucks_guide_specs_and_3d_cone_scoring() -> None:
    fa18 = radar_spec_for_aircraft("FA-18C_hornet")
    assert fa18.radar_name == "AN/APG-73"
    assert fa18.gimbal_az_deg == 70.0
    assert fa18.range_scales_nm == (5, 10, 20, 40, 80, 160)
    assert fa18.hacq_range_nm == 10.0
    assert fa18.lhacq_range_nm == 40.0

    f14 = radar_spec_for_aircraft("F-14B")
    assert f14.radar_name == "AN/AWG-9"
    assert f14.has_pulse_notch_mode
    assert f14.pulse_stt_max_nm == 50.0
    assert f14.range_scales_nm == (25, 50, 100, 200, 400)
    assert radar_spec_for_aircraft("F-14A-135-GR") == f14

    f16 = radar_spec_for_aircraft("F-16C_50")
    assert f16.radar_name == "AN/APG-68(V)5"
    assert f16.acm_max_range_nm == 20.0

    f5 = radar_spec_for_aircraft("F-5E-3_FC")
    assert f5.radar_name == "AN/APQ-159"
    assert f5.gimbal_az_deg == 45.0
    assert f5.wvr_only

    su27 = radar_spec_for_aircraft("Su-27")
    assert su27.radar_name == "N001 Mech"
    assert su27.discrete_az_zones
    assert su27.requires_single_prf_for_tws

    mig29s = radar_spec_for_aircraft("MiG-29S")
    assert mig29s.radar_name == "N019 Rubin"
    assert mig29s.gimbal_el_down_deg == 38.0
    assert mig29s.tws_max_tracks == 2
    assert radar_spec_for_aircraft("MiG-29A").tws_max_tracks == 10
    assert radar_spec_for_aircraft("UnknownJet").aircraft_family == "generic"

    # Continuous lethal threat ranking: 41 NM HOT MiG-23MLD beats 126 NM A-50 AWACS!
    mig = score_radar_target(
        "MiG1",
        "MiG-23MLD",
        "1",
        41.0,
        120,
        60,
        2,
        20000,
        20000.0,
        aspect="HOT",
        speed_kt=500,
        spec=f14,
    )
    awacs = score_radar_target(
        "AWACS",
        "A-50",
        "2",
        126.0,
        80,
        15,
        12,
        28000,
        20000.0,
        aspect="BEAM",
        speed_kt=350,
        spec=f14,
    )
    assert mig.threat_score > awacs.threat_score
    assert mig.in_gimbal
    assert mig.in_radar_range
    assert not awacs.in_radar_range

    # Striker, heli, generic target classes + FLANK / DRAGGING / unknown aspects
    su24 = score_radar_target(
        "S1", "Su-24M", "3", 18.0, 90, 0, 12, 5000, 5000.0, aspect="FLANK", speed_kt=440, spec=fa18
    )
    ka50 = score_radar_target(
        "H1",
        "Ka-50",
        "4",
        12.0,
        90,
        0,
        12,
        1000,
        5000.0,
        aspect="DRAGGING",
        speed_kt=120,
        spec=fa18,
    )
    unk = score_radar_target(
        "U1", "DroneX", "5", 15.0, 90, 0, 12, 10000, 5000.0, aspect="", speed_kt=200
    )
    assert su24.threat_score > ka50.threat_score
    assert unk.in_gimbal

    # MiG-29 asymmetric elevation (-38 deg down) and rear-hemisphere range (19 NM)
    low = score_radar_target(
        "Low", "F-16C", "6", 2.5, 90, 0, 12, 500, 20000.0, aspect="HOT", speed_kt=450, spec=mig29s
    )
    assert not low.in_el_cone
    assert not low.in_gimbal
    rear_far = score_radar_target(
        "Rear",
        "F-16C",
        "7",
        24.0,
        90,
        0,
        12,
        20000,
        20000.0,
        aspect="DRAGGING",
        speed_kt=450,
        spec=mig29s,
    )
    assert not rear_far.in_radar_range


def test_parse_indicators_and_format_radar_state() -> None:
    assert parse_indicators_radar_state("   ") == {}
    sample = (
        "session=s1\naircraft=FA-18C_hornet\nmodel_time=12.0\n"
        "[IND 3]\nRadar_operating_condition=OPR\nRadar_mode=STT\nRadarRange_VS_scaleMax=40\n"
        "[IND 2]\nMaster_Arm_Status=ARM\n"
        "[PARAMS]\nHMD_IN_FCR_AA_AIM120_ACT:1.0\nHMD_IN_AA_TD_ALTITUDE:14500.4\n"
        "HMD_IN_WINDOW_8_TARGET_DESIGNATED:1.0\nplain_line_without_sep\n"
    )
    parsed = parse_indicators_radar_state(sample)
    assert parsed["power"] == "opr"
    assert parsed["mode"] == "STT"
    assert parsed["range_scale_nm"] == 40
    assert parsed["locked"] is True
    assert parsed["master_arm"] == "ARM"
    assert parsed["active_weapon"] == "AIM-120"
    assert parsed["locked_alt_ft"] == 14500
    assert parsed["radar_page_visible"] is True

    # AIM-7 / AIM-9 / bad altitude float / generic FCR fallback NO RAD
    sample2 = "HMD_IN_AIM7_SEEKER_SHOW:1.0\nHMD_IN_AA_TD_ALTITUDE:nan_bad\nFCR_Page_Mode=NO RAD\n"
    p2 = parse_indicators_radar_state(sample2)
    assert p2["active_weapon"] == "AIM-7"
    assert p2["mode"] == "NO_RAD"
    p3 = parse_indicators_radar_state("HMD_IN_AA_Aim9Locked:1.0\nHMD_IN_AA_TD_ALTITUDE:0.5\n")
    assert p3["active_weapon"] == "AIM-9"
    assert p3["locked"] is True
    assert "locked_alt_ft" not in p3
    assert "LOCKED" in format_radar_state(RadarState(locked=True))

    assert format_radar_state(RadarState()) == ""
    s_full = RadarState(
        power="opr",
        mode="TWS",
        range_scale_nm=40,
        elev_deg=-2.5,
        locked=True,
        shoot_cue=True,
        locked_range_nm=18.2,
        active_weapon="AIM-120",
        master_mode="A/A",
        master_arm="ARM",
        hmd_on=True,
    )
    txt = format_radar_state(s_full)
    assert "OPR" in txt
    assert "mode TWS (40 NM)" in txt
    assert "LOCKED SHOOT (18.2 NM)" in txt
    assert "elev -2.5 deg" in txt
    assert "HMD ON" in txt

    s_band = RadarState(
        power="stby",
        range_scale_nm=80,
        elev_band_ft=(5000, 15000),
        track_count=3,
        hmd_on=False,
    )
    txt2 = format_radar_state(s_band)
    assert "range 80 NM" in txt2
    assert "scan 5000-15000 ft" in txt2
    assert "tracking 3" in txt2
    assert "HMD OFF" in txt2
    assert "NO LOCK" in format_radar_state(RadarState(power="opr", mode="RWS"))


def test_solve_radar_engagement_per_module_and_no_solution() -> None:
    fa18 = radar_spec_for_aircraft("FA-18C_hornet")
    st_rws = RadarState(power="opr", mode="RWS", range_scale_nm=80, elev_deg=0.0, master_mode="A/G")

    # Empty targets -> NO SOLUTION
    p_empty = solve_radar_engagement((), st_rws, spec=fa18)
    assert not p_empty.has_solution
    assert "NO SOLUTION (AN/APG-73)" in p_empty.no_solution_reason

    # Outside azimuth cone -> NO SOLUTION with heading turn
    t_az = score_radar_target(
        "Side",
        "MiG-29A",
        "1",
        15.0,
        180,
        82,
        3,
        15000,
        15000.0,
        aspect="HOT",
        speed_kt=480,
        spec=fa18,
    )
    p_az = solve_radar_engagement((t_az,), st_rws, intent="nearest", spec=fa18)
    assert not p_az.has_solution
    assert "NO SOLUTION (AN/APG-73)" in p_az.no_solution_reason
    assert "180" in p_az.need_turn

    # Outside elevation cone (MiG-29 -38 deg down) -> NO SOLUTION with pitch down
    m29 = radar_spec_for_aircraft("MiG-29A")
    t_el = score_radar_target(
        "Under", "F-16C", "2", 2.0, 90, 0, 12, 1000, 20000.0, aspect="HOT", speed_kt=450, spec=m29
    )
    p_el = solve_radar_engagement((t_el,), st_rws, spec=m29)
    assert not p_el.has_solution
    assert "elevation cone" in p_el.no_solution_reason
    assert "down" in p_el.need_turn

    # Hornet WVR gazed (HACQ) + non-gazed VACQ / WACQ / BST + BVR TWS
    t_gaze = score_radar_target(
        "Close",
        "MiG-29A",
        "3",
        4.0,
        90,
        5,
        12,
        10000,
        10000.0,
        aspect="HOT",
        speed_kt=480,
        from_gaze=True,
        spec=fa18,
    )
    p_hacq = solve_radar_engagement(
        (t_gaze,), RadarState(power="off", elev_band_ft=(8000, 12000)), intent="gaze", spec=fa18
    )
    assert p_hacq.has_solution
    assert p_hacq.desired_mode == "HACQ"
    assert p_hacq.elev_delta_deg == 0.0

    t_vacq = score_radar_target(
        "High",
        "MiG-29A",
        "4",
        4.0,
        90,
        2,
        12,
        16000,
        10000.0,
        aspect="HOT",
        speed_kt=480,
        spec=fa18,
    )
    p_vacq = solve_radar_engagement(
        (t_vacq,), RadarState(power="opr", elev_band_ft=(1000, 5000)), intent="nearest", spec=fa18
    )
    assert p_vacq.desired_mode == "ACM"
    assert p_vacq.desired_acm_submode == "VACQ"

    t_wacq = score_radar_target(
        "Off",
        "MiG-29A",
        "5",
        8.0,
        110,
        20,
        1,
        10000,
        10000.0,
        aspect="HOT",
        speed_kt=480,
        spec=fa18,
    )
    p_wacq = solve_radar_engagement((t_wacq,), st_rws, intent="nearest", spec=fa18)
    assert p_wacq.desired_mode == "ACM"
    assert p_wacq.desired_acm_submode == "WACQ"


def test_solve_radar_engagement_f14_f16_f5_su27() -> None:
    f14 = radar_spec_for_aircraft("F-14B")
    f16 = radar_spec_for_aircraft("F-16C_50")
    f5 = radar_spec_for_aircraft("F-5E-3_FC")
    su27 = radar_spec_for_aircraft("Su-27")
    st_rws = RadarState(power="opr", mode="RWS", range_scale_nm=80, elev_deg=0.0, master_mode="A/G")
    # F-14B AWG-9: beaming -> P-STT PULSE; 12 NM -> PAL; 4 NM high -> VSL_HI; low -> VSL_LO
    t_beam = score_radar_target(
        "Notch",
        "MiG-23MLD",
        "6",
        30.0,
        90,
        10,
        12,
        20000,
        20000.0,
        aspect="BEAM",
        speed_kt=450,
        spec=f14,
    )
    p_pstt = solve_radar_engagement((t_beam,), st_rws, has_fox3=False, has_fox1=True, spec=f14)
    assert p_pstt.has_solution
    assert p_pstt.desired_mode == "P-STT"
    assert p_pstt.desired_prf == "PULSE"
    assert p_pstt.desired_range_nm == 50

    t_pal = score_radar_target(
        "Mid",
        "MiG-23MLD",
        "7",
        12.0,
        90,
        10,
        12,
        20000,
        20000.0,
        aspect="HOT",
        speed_kt=450,
        spec=f14,
    )
    assert solve_radar_engagement((t_pal,), st_rws, spec=f14).desired_acm_submode == "PAL"

    t_vhi = score_radar_target(
        "Hi", "MiG-23MLD", "8", 3.0, 90, 2, 12, 27000, 20000.0, aspect="HOT", speed_kt=450, spec=f14
    )
    assert solve_radar_engagement((t_vhi,), st_rws, spec=f14).desired_acm_submode == "VSL_HI"

    t_vlo = score_radar_target(
        "Lo", "MiG-23MLD", "9", 3.0, 90, 2, 12, 19000, 20000.0, aspect="HOT", speed_kt=450, spec=f14
    )
    assert solve_radar_engagement((t_vlo,), st_rws, spec=f14).desired_acm_submode == "VSL_LO"

    # F-16C Viper VERT / HUD / BORE
    t_f16v = score_radar_target(
        "V", "MiG-29A", "10", 6.0, 90, 5, 12, 29000, 20000.0, aspect="HOT", speed_kt=450, spec=f16
    )
    assert solve_radar_engagement((t_f16v,), st_rws, spec=f16).desired_acm_submode == "VERT"
    t_f16b = score_radar_target(
        "B", "MiG-29A", "11", 15.0, 90, 5, 12, 20000, 20000.0, aspect="HOT", speed_kt=450, spec=f16
    )
    assert solve_radar_engagement((t_f16b,), st_rws, spec=f16).desired_acm_submode == "BORE"

    # F-5E AN/APQ-159 DG / DM / MSL
    t_dg = score_radar_target(
        "G", "MiG-21", "12", 0.7, 90, 0, 12, 10000, 10000.0, aspect="HOT", speed_kt=400, spec=f5
    )
    p_dg = solve_radar_engagement((t_dg,), st_rws, has_fox3=False, has_ir=False, spec=f5)
    assert p_dg.desired_acm_submode == "DG"
    assert p_dg.desired_weapon_class == "gun"
    t_dm = score_radar_target(
        "D", "MiG-21", "13", 3.5, 90, 0, 12, 10000, 10000.0, aspect="HOT", speed_kt=400, spec=f5
    )
    assert (
        solve_radar_engagement(
            (t_dm,), st_rws, has_fox3=False, has_ir=True, spec=f5
        ).desired_acm_submode
        == "DM"
    )

    # Su-27 N001 discrete azimuth zone & single PRF for TWS
    t_su_r = score_radar_target(
        "R",
        "F-15C",
        "14",
        30.0,
        130,
        40,
        1,
        20000,
        20000.0,
        aspect="DRAGGING",
        speed_kt=400,
        spec=su27,
    )
    p_su = solve_radar_engagement((t_su_r,), st_rws, intent="all_tws", spec=su27)
    assert p_su.desired_az_zone == "RIGHT"
    assert p_su.desired_prf == "MED"
    assert not p_su.has_solution
    f15 = radar_spec_for_aircraft("F-15C")
    t_f15_wvr = score_radar_target(
        "C1", "MiG-29A", "15", 6.0, 90, 5, 12, 20000, 20000.0, aspect="HOT", speed_kt=450, spec=f15
    )
    assert solve_radar_engagement((t_f15_wvr,), st_rws, spec=f15).desired_acm_submode == "VS"
    t_c1 = score_radar_target(
        "T1", "Su-24M", "16", 18.0, 90, 0, 12, 5000, 5000.0, aspect="HOT", speed_kt=450, spec=f15
    )
    t_c2 = score_radar_target(
        "T2",
        "Su-24M",
        "17",
        19.0,
        100,
        10,
        1,
        5000,
        5000.0,
        aspect="HOT",
        speed_kt=450,
        from_gaze=True,
        spec=f15,
    )
    st_lk = RadarState(
        power="opr", mode="TWS", range_scale_nm=40, locked=True, locked_target_id="16"
    )
    p_cyc_g = solve_radar_engagement((t_c1, t_c2), st_lk, intent="cycle", spec=f15)
    assert p_cyc_g.target is not None
    assert p_cyc_g.target.name == "T2"
    assert (
        solve_radar_engagement((t_c1, t_c2), st_rws, intent="nearest", spec=f15).desired_mode
        == "TWS"
    )


def test_world_state_bios_and_radar_state_parsing(tmp_path: Path) -> None:
    class _FakeOut:
        def __init__(self, v: int) -> None:
            self._v = v

        def read(self, _m: Any) -> int:
            return self._v

    class _FakeCat:
        def __init__(self, data: dict[str, int]) -> None:
            self._d = data

        def control(self, cid: str) -> Any:
            if cid not in self._d:
                return None
            return types.SimpleNamespace(outputs=(_FakeOut(self._d[cid]),))

    def _cat(data: dict[str, int]) -> Any:
        return cast(Any, _FakeCat(data))

    # Hornet BIOS
    b1 = world_state._read_bios_radar_fields(
        _cat(
            {
                "RADAR_SW": 2,
                "LS_LOCK": 1,
                "LS_SHOOT": 1,
                "THROTTLE_RADAR_ELEV": 32768,
                "MASTER_MODE_AA_LT": 1,
                "MASTER_ARM_SW": 1,
                "HMD_OFF_BRT": 45000,
            }
        ),
        b"",
    )
    assert b1["power"] == "opr"
    assert b1["locked"]
    assert b1["shoot_cue"]
    assert b1["master_mode"] == "A/A"
    assert b1["master_arm"] == "ARM"
    assert b1["hmd_on"] is True
    assert (
        world_state._read_bios_radar_fields(_cat({"RADAR_SW": 0, "MASTER_MODE_AG_LT": 1}), b"")[
            "power"
        ]
        == "off"
    )

    # Viper BIOS
    assert (
        world_state._read_bios_radar_fields(_cat({"FCR_PWR_SW": 0, "RF_SW": 2}), b"")["power"]
        == "off"
    )
    assert (
        world_state._read_bios_radar_fields(_cat({"FCR_PWR_SW": 1, "RF_SW": 1}), b"")["power"]
        == "stby"
    )
    assert (
        world_state._read_bios_radar_fields(_cat({"FCR_PWR_SW": 1, "RF_SW": 2}), b"")["power"]
        == "opr"
    )

    # Tomcat BIOS
    b_f14 = world_state._read_bios_radar_fields(
        _cat(
            {
                "RIO_HCS_WCS_PW_L": 1,
                "RIO_RADAR_TWSAUTO": 1,
                "RIO_RADAR_100": 1,
                "PLT_SEAM_LOCK": 1,
                "PLT_MASTER_ARM_SW": 0,
            }
        ),
        b"",
    )
    assert b_f14["power"] == "opr"
    assert b_f14["mode"] == "TWS_AUTO"
    assert b_f14["range_scale_nm"] == 100
    assert b_f14["locked"] is True
    assert b_f14["master_arm"] == "ARM"

    # Merge Export + indicators.txt + BIOS (including stale session skip)
    ind_dir = tmp_path / "dcsctl"
    ind_dir.mkdir()
    (ind_dir / "indicators.txt").write_text(
        "session=s1\n[IND 3]\nRadar_mode=TWS\nRadarRange_VS_scaleMax=40\n"
        "Radar_operating_condition=OPR\n",
        encoding="utf-8",
    )
    st = {
        "session": "s1",
        "flight.radar.on": "true",
        "flight.navigation.SystemMode.master": "BVR",
        "flight.navigation.SystemMode.submode": "RWS",
        "flight.radar.scale_m": "148160",
        "flight.radar.scan_elev_deg": "3.5",
        "flight.radar.launch_auth": "true",
        "flight.radar.locked_count": "1",
        "flight.radar.locked.1": "16782080|18.4|450",
        "flight.radar.track_count": "4",
        "flight.gaze.world.1": "Bandit 1|Su-24M|air|hostile|18.4|4.2|5000|460|HOT|16782080",
    }
    rs = world_state._parse_dcs_radar_state(tmp_path, st, {"hmd_on": True, "locked": True})
    assert rs.power == "opr"
    assert rs.mode == "TWS"
    assert rs.range_scale_nm == 40
    assert rs.locked
    assert rs.shoot_cue
    assert rs.locked_target_id == "16782080"
    assert rs.track_count == 4
    assert rs.hmd_on is True
    assert "indicators" in rs.source
    assert "export" in rs.source
    assert "bios" in rs.source

    # Stale session in indicators.txt is ignored cleanly
    assert world_state._read_indicators_file(tmp_path, "other-sess") == {}

    # Gaze 10-field aspect + obj_id parsing
    gz = world_state._parse_dcs_world_gaze(st)
    assert len(gz) == 1
    assert gz[0].aspect == "HOT"
    assert gz[0].obj_id == "16782080"


def test_send_jester_bind_and_proxy_actions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, Any]] = []
    fake_cmds = [
        types.SimpleNamespace(label="Radar - TWS Mode", unavailable=""),
        types.SimpleNamespace(label="Radar - STT Lock Enemy Ahead", unavailable=""),
    ]
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-14B", "session": "s1"})
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_cmds)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: f"bind:{t.label}")

    def _fake_exec(_s: Any, cid: str, *_a: Any, **_k: Any) -> str:
        calls.append(("bind", cid))
        return f"exec {cid}"

    def _fake_jester(_p: Any, _ac: str, cid: str, val: Any, *_a: Any, **_k: Any) -> str:
        calls.append(("proxy", (cid, val)))
        return "jester ok"

    monkeypatch.setattr(dcs_tools, "execute", _fake_exec)
    monkeypatch.setattr(native_commands, "execute_jester", _fake_jester)
    settings = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    stop = threading.Event()
    assert "Radar - TWS Mode" in cockpit_ops.send_jester(settings, "tws", stop)
    assert "STT Lock Enemy Ahead" in cockpit_ops.send_jester(settings, "stt_enemy_ahead", stop)
    assert cockpit_ops.send_jester(settings, "radar_track_2", stop) == "jester ok"
    assert calls[0] == ("bind", "bind:Radar - TWS Mode")
    assert calls[2] == ("proxy", ("10024", 0.02))


def test_execute_radar_targeting_hornet_tomcat_and_ops_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    combat_profiles.reset_winchester_state()
    stop = threading.Event()
    s_off = ChatSettings(cockpit_commands=False, dcs_dir=str(tmp_path))
    with pytest.raises(InvalidInputError):
        auto_radar.execute_radar_targeting(s_off, action="acquire", stop=stop)

    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    ev_set = threading.Event()
    ev_set.set()
    with pytest.raises(InterruptedError):
        auto_radar.execute_radar_targeting(s_on, action="acquire", stop=ev_set)

    # Warbird honest no-radar response
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"aircraft": "P-51D", "session": "s1"},
    )
    assert "no air-to-air radar" in auto_radar.execute_radar_targeting(
        s_on, action="acquire", stop=stop
    )

    # Fake Hornet cockpit setup
    executed: list[str] = []
    fake_tools = [
        types.SimpleNamespace(
            label=lbl,
            category="HOTAS",
            identifier="",
            interface="bind",
            value_schema="",
            unavailable="",
        )
        for lbl in (
            "Radar Switch - OPR",
            "A/A Master Mode Button",
            "Select AMRAAM",
            "Select Sidewinder",
            "Right MDI PB 5",
            "Right MDI PB 11",
            "Right MDI PB 12",
            "Right MDI PB 13",
            "Sensor Control Switch - Fwd",
            "Sensor Control Switch - Right",
            "Sensor Control Switch - Left",
            "Sensor Control Switch - Aft",
            "Undesignate/Nose Wheel Steer Switch",
            "Radar Elevation Control Up",
            "Radar Elevation Control Down",
            "Scan Zone Right",
            "Dogfight/Resume Search Switch - FWD",
            "Dogfight/Resume Search Switch - AFT",
            "Dogfight/Resume Search Switch - CENTER-PRESS",
        )
    ] + [
        types.SimpleNamespace(
            label="HMD OFF/BRT",
            identifier="HMD_OFF_BRT",
            interface="set_state",
            value_schema="int",
            unavailable="",
        )
    ]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.identifier or t.label)

    def _rec_exec(_s: Any, cid: str, val: Any, *_a: Any, **_k: Any) -> str:
        executed.append(f"{cid}:{val}" if val is not None else cid)
        return "ok"

    def _rec_jester(_s: Any, act: str, _st: Any) -> str:
        executed.append(f"jester:{act}")
        return f"jester:{act}"

    monkeypatch.setattr(dcs_tools, "execute", _rec_exec)
    monkeypatch.setattr(cockpit_ops, "send_jester", _rec_jester)

    # 1) Hornet NO SOLUTION when bandit is 85 deg right -> ZERO lock buttons mashed!
    st_h = {
        "aircraft": "FA-18C_hornet",
        "session": "s-h1",
        "flight.altitude_msl_m": "3048",
        "flight.tas_mps": "220",
        "flight.self.Heading": "0.0",
        "flight.payload.stores": "4xAIM-120C, 2xAIM-9X",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: st_h)
    snap_out = TacticalSnapshot(
        session="s-h1",
        model_time_s=10.0,
        contacts=(
            TacticalContact(
                name="Side1",
                type_name="MiG-29A",
                coalition=1,
                x=2000.0,
                y=3048.0,
                z=25000.0,
                vx=-180.0,
                vz=0.0,
            ),
        ),
    )
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap_out, 0.0, 0.0, 0.0)
    )
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(
            power="opr", mode="RWS", range_scale_nm=80, radar_page_visible=True
        ),
    )
    out_no = auto_radar.execute_radar_targeting(s_on, action="acquire", intent="nearest", stop=stop)
    assert "NO SOLUTION (AN/APG-73)" in out_no
    assert executed == []

    # 2) Hornet WVR gaze acquire -> HMD ON, Sidewinder, Helmet HACQ (SCS Fwd) FIRST
    st_gaze = {
        **st_h,
        "flight.gaze.world.1": "MiG1|MiG-29A|air|hostile|4.0|2.5|10000|480|HOT|991",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: st_gaze)
    monkeypatch.setattr(world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: None)
    wvr_locked = RadarState(
        power="opr", mode="STT", range_scale_nm=10, hmd_on=True, locked=True, shoot_cue=True
    )
    states_wvr = iter(
        [
            RadarState(power="opr", mode="RWS", range_scale_nm=40, hmd_on=False, locked=False),
            RadarState(power="opr", mode="RWS", range_scale_nm=10, hmd_on=True, locked=False),
            wvr_locked,
        ]
    )
    monkeypatch.setattr(
        world_state, "read_live_radar_state", lambda *_a, **_k: next(states_wvr, wvr_locked)
    )
    out_wvr = auto_radar.execute_radar_targeting(s_on, action="acquire", intent="gaze", stop=stop)
    assert "Shoot cue! Locked MiG-29A" in out_wvr
    assert "HMD_OFF_BRT:45000" in executed
    assert "Select Sidewinder" in executed
    assert "Sensor Control Switch - Fwd" in executed


def test_execute_radar_targeting_tws_tomcat_and_ops_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    combat_profiles.reset_winchester_state()
    stop = threading.Event()
    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    executed: list[str] = []
    fake_tools = [
        types.SimpleNamespace(
            label=lbl,
            category="HOTAS",
            identifier="",
            interface="bind",
            value_schema="",
            unavailable="",
        )
        for lbl in (
            "Select AMRAAM",
            "Select Sidewinder",
            "Right MDI PB 5",
            "Right MDI PB 11",
            "Right MDI PB 12",
            "Right MDI PB 13",
            "Sensor Control Switch - Fwd",
            "Sensor Control Switch - Right",
            "Undesignate/Nose Wheel Steer Switch",
        )
    ]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.identifier or t.label)

    def _rec_exec(_s: Any, cid: str, val: Any, *_a: Any, **_k: Any) -> str:
        executed.append(f"{cid}:{val}" if val is not None else cid)
        return "ok"

    def _rec_jester(_s: Any, act: str, _st: Any) -> str:
        executed.append(f"jester:{act}")
        return f"jester:{act}"

    monkeypatch.setattr(dcs_tools, "execute", _rec_exec)
    monkeypatch.setattr(cockpit_ops, "send_jester", _rec_jester)
    st_h = {
        "aircraft": "FA-18C_hornet",
        "session": "s-h2",
        "flight.altitude_msl_m": "3048",
        "flight.tas_mps": "220",
        "flight.self.Heading": "0.0",
        "flight.payload.stores": "4xAIM-120C, 2xAIM-9X",
    }
    # 3) Hornet BVR all_tws (no gaze yet -> picks Su1) then look at Su2 + cycle_target!
    executed.clear()
    snap_tws = TacticalSnapshot(
        session="s-h2",
        model_time_s=20.0,
        contacts=(
            TacticalContact(
                name="Su1",
                type_name="Su-24M",
                coalition=1,
                x=33000.0,
                y=1524.0,
                z=2000.0,
                vx=-220.0,
                vz=0.0,
            ),
            TacticalContact(
                name="Su2",
                type_name="Su-24M",
                coalition=1,
                x=35000.0,
                y=3048.0,
                z=7000.0,
                vx=-220.0,
                vz=0.0,
            ),
        ),
    )
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: st_h)
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap_tws, 0.0, 0.0, 0.0)
    )
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(
            power="opr",
            mode="RWS",
            range_scale_nm=80,
            radar_page_visible=True,
            active_weapon="AIM-120",
        ),
    )
    out_tws = auto_radar.execute_radar_targeting(
        s_on, action="acquire", intent="all_tws", stop=stop
    )
    assert "TWS searching for Su-24M" in out_tws
    assert "Right MDI PB 5" in executed
    assert "Right MDI PB 13" in executed
    assert "Right MDI PB 12" in executed
    assert "Select AMRAAM" not in executed  # Already selected!

    # Cycle in TWS looking at Su2 (10000 ft): steps Undesignate, NEVER PB 5 or SCS Right!
    st_tws = {
        **st_h,
        "flight.gaze.world.1": "Su2|Su-24M|air|hostile|19.2|1.8|10000|430|HOT|202",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: st_tws)
    executed.clear()
    cyc_states = iter(
        [
            RadarState(
                power="opr",
                mode="TWS",
                range_scale_nm=40,
                radar_page_visible=True,
                active_weapon="AIM-120",
                locked=True,
                locked_alt_ft=5000,
                track_count=2,
            ),
            RadarState(
                power="opr",
                mode="TWS",
                range_scale_nm=40,
                radar_page_visible=True,
                active_weapon="AIM-120",
                locked=True,
                locked_alt_ft=10000,
                track_count=2,
            ),
            RadarState(
                power="opr",
                mode="TWS",
                range_scale_nm=40,
                radar_page_visible=True,
                active_weapon="AIM-120",
                locked=True,
                locked_alt_ft=10000,
                track_count=2,
            ),
        ]
    )
    monkeypatch.setattr(world_state, "read_live_radar_state", lambda *_a, **_k: next(cyc_states))
    out_cyc = auto_radar.execute_radar_targeting(s_on, action="cycle", prefer_gaze=True, stop=stop)
    assert "Locked Su-24M" in out_cyc
    assert "Undesignate/Nose Wheel Steer Switch" in executed
    assert "Right MDI PB 5" not in executed
    assert "Sensor Control Switch - Right" not in executed

    # 4) drop_lock cleanly undesignates
    executed.clear()
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(power="opr", mode="RWS", locked=False),
    )
    out_drop = auto_radar.execute_radar_targeting(s_on, action="drop", stop=stop)
    assert "Lock dropped (RWS)" in out_drop
    assert executed == ["Undesignate/Nose Wheel Steer Switch"]


def test_execute_radar_targeting_tomcat_and_ops_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    combat_profiles.reset_winchester_state()
    stop = threading.Event()
    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    executed: list[str] = []
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [])

    def _rec_jester(_s: Any, act: str, _st: Any) -> str:
        executed.append(f"jester:{act}")
        return f"jester:{act}"

    monkeypatch.setattr(cockpit_ops, "send_jester", _rec_jester)
    # 5) F-14B AWG-9 beaming target -> P-STT (stt_enemy_ahead + toggle_pd_pstt) & Jester track cycle
    executed.clear()
    st_f14 = {
        "aircraft": "F-14B",
        "session": "s-f14",
        "flight.altitude_msl_m": "6096",
        "flight.tas_mps": "230",
        "flight.self.Heading": "0.0",
        "flight.payload.stores": "2xAIM-7M, 2xAIM-9M",
    }
    snap_beam = TacticalSnapshot(
        session="s-f14",
        model_time_s=30.0,
        contacts=(
            TacticalContact(
                name="Flogger1",
                type_name="MiG-23MLD",
                coalition=1,
                x=55000.0,
                y=6096.0,
                z=5000.0,
                vx=0.0,
                vz=230.0,
            ),
            TacticalContact(
                name="Flogger2",
                type_name="MiG-23MLD",
                coalition=1,
                x=60000.0,
                y=6096.0,
                z=-5000.0,
                vx=-230.0,
                vz=0.0,
            ),
        ),
    )
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: st_f14)
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap_beam, 0.0, 0.0, 0.0)
    )
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(power="stby", mode="RWS", range_scale_nm=100),
    )
    out_f14 = auto_radar.execute_radar_targeting(
        s_on, action="acquire", intent="nearest", mode="P-STT", stop=stop
    )
    assert "MiG-23MLD" in out_f14
    assert "jester:wcs_on" in executed
    assert "jester:stt_enemy_ahead" in executed
    assert "jester:toggle_pd_pstt" in executed

    executed.clear()
    out_f14_cyc = auto_radar.execute_radar_targeting(
        s_on, action="cycle", prefer_gaze=False, stop=stop
    )
    assert any(c.startswith("jester:radar_track_") for c in executed)
    assert out_f14_cyc

    # 6) sim_assistant._ops_tool dispatches radar tools freely (zero speech-regex blocking!)
    store = ChatStore(tmp_path / "chat")
    store.save_settings(s_on)
    res_drop, _ = sim_assistant._ops_tool(
        store, s_on, "drop_lock", {}, stop, user_text="don't lock"
    )
    assert res_drop is not None
    assert "Lock dropped" in res_drop
    res_frust, _ = sim_assistant._ops_tool(
        store,
        s_on,
        "acquire_target",
        {"intent": "gaze"},
        stop,
        user_text="why aren't we locking that guy?",
    )
    assert res_frust is not None
    assert "MiG-23MLD" in res_frust
    res_cyc, _ = sim_assistant._ops_tool(
        store, s_on, "cycle_target", {}, stop, user_text="switch to the next guy"
    )
    assert res_cyc is not None


class _FastStop(threading.Event):
    def wait(self, timeout: float | None = None) -> bool:
        _ = timeout
        return self.is_set()


def _install_hornet_mock(monkeypatch: pytest.MonkeyPatch, executed: list[str]) -> dict[str, str]:
    fake_tools = [
        types.SimpleNamespace(
            label=lbl,
            category="HOTAS",
            identifier="",
            interface="bind",
            value_schema="",
            unavailable="",
        )
        for lbl in (
            "Master Arm Switch - ARM",
            "Select Sparrow",
            "Select Sidewinder",
            "Right MDI PB 5",
            "Right MDI PB 11",
            "Right MDI PB 12",
            "Right MDI PB 13",
            "Sensor Control Switch - Fwd",
            "Sensor Control Switch - Right",
            "Sensor Control Switch - Left",
            "Sensor Control Switch - Aft",
            "Undesignate/Nose Wheel Steer Switch",
            "Radar Elevation Control Up",
            "Radar Elevation Control Down",
        )
    ]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.identifier or t.label)

    def _rec_exec(_s: Any, cid: str, val: Any = None, *_a: Any, **_k: Any) -> str:
        executed.append(f"{cid}:{val}" if val else cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _rec_exec)
    st_h = {
        "aircraft": "FA-18C_hornet",
        "session": "s-acm",
        "flight.altitude_msl_m": "3658",
        "flight.altitude_agl_m": "3658",
        "flight.tas_mps": "230",
        "flight.self.Heading": "0.0",
        "flight.payload.stores": "6xAIM-7M, 2xAIM-9M",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: st_h)
    return st_h


def test_hornet_acm_exit_and_wvr_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    combat_profiles.reset_winchester_state()
    stop = _FastStop()
    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    executed: list[str] = []
    _install_hornet_mock(monkeypatch, executed)

    # WVR at 7.5 NM (> 5.5 NM VACQ max): skips VACQ, tries WACQ+HACQ, falls back to AACQ.
    snap_wvr = TacticalSnapshot(
        session="s-acm",
        model_time_s=10.0,
        contacts=(
            TacticalContact(
                name="MiG1",
                type_name="MiG-29A",
                coalition=1,
                x=13890.0,
                y=4200.0,
                z=2500.0,
                vx=-220.0,
                vz=0.0,
            ),
        ),
    )
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap_wvr, 0.0, 0.0, 0.0)
    )
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(
            power="opr",
            mode="RWS",
            range_scale_nm=10,
            radar_page_visible=True,
            active_weapon="AIM-7",
            master_arm="SAFE",
            locked=False,
        ),
    )
    auto_radar.execute_radar_targeting(s_on, action="acquire", intent="nearest", stop=stop)
    assert "Master Arm Switch - ARM" in executed
    assert "Sensor Control Switch - Left" in executed
    assert "Sensor Control Switch - Aft" not in executed
    assert "Undesignate/Nose Wheel Steer Switch" in executed
    assert "Sensor Control Switch - Right" in executed

    # Hornet left in 10 NM ACM exits ACM (Undesignate) before BVR range-up (Right MDI PB 11).
    executed.clear()
    with combat_profiles._power_lock:
        combat_profiles._radar_in_acm.add(("FA-18C_hornet", "s-acm"))
    snap_bvr = TacticalSnapshot(
        session="s-acm",
        model_time_s=20.0,
        contacts=(
            TacticalContact(
                name="MiG2",
                type_name="MiG-29A",
                coalition=1,
                x=55560.0,
                y=9754.0,
                z=0.0,
                vx=-250.0,
                vz=0.0,
            ),
        ),
    )
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap_bvr, 0.0, 0.0, 0.0)
    )
    st_rws10 = RadarState(
        power="opr",
        mode="RWS",
        range_scale_nm=10,
        radar_page_visible=True,
        active_weapon="AIM-7",
        master_arm="ARM",
    )
    st_locked40 = st_rws10.model_copy(update={"range_scale_nm": 40, "locked": True})
    bvr_states = iter([st_rws10, st_rws10, st_locked40])
    monkeypatch.setattr(
        world_state, "read_live_radar_state", lambda *_a, **_k: next(bvr_states, st_locked40)
    )
    out_bvr = auto_radar.execute_radar_targeting(
        s_on, action="acquire", intent="nearest", stop=stop
    )
    assert "Locked MiG-29A" in out_bvr
    assert executed.index("Undesignate/Nose Wheel Steer Switch") < executed.index("Right MDI PB 11")


def test_hornet_continuous_elev_tracking(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    combat_profiles.reset_winchester_state()
    stop = _FastStop()
    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    executed: list[str] = []
    _install_hornet_mock(monkeypatch, executed)
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(
            power="opr",
            mode="RWS",
            range_scale_nm=40,
            radar_page_visible=True,
            active_weapon="AIM-7",
            master_arm="ARM",
        ),
    )

    def _run_at(name: str, utype: str, x_m: float, y_m: float) -> None:
        executed.clear()
        snap = TacticalSnapshot(
            session="s-acm",
            model_time_s=30.0,
            contacts=(
                TacticalContact(name=name, type_name=utype, coalition=1, x=x_m, y=y_m, z=0.0),
            ),
        )
        monkeypatch.setattr(
            world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap, 0.0, 0.0, 0.0)
        )
        auto_radar.execute_radar_targeting(s_on, action="acquire", intent="nearest", stop=stop)

    # 25 NM low (~ -4.2 deg) -> 1 pulse DOWN (est -6 deg); 22 NM (~ -4.8 deg) -> zero drift.
    _run_at("SuLow", "Su-24M", 46300.0, 250.0)
    assert executed.count("Radar Elevation Control Down") == 1
    _run_at("SuLow", "Su-24M", 40744.0, 250.0)
    assert "Radar Elevation Control Down" not in executed
    assert "Radar Elevation Control Up" not in executed
    # 11 NM low (~ -9.5 deg) -> extra DOWN pulse; then high MiG (+8 deg) -> slews UP from -12 deg.
    _run_at("SuLow", "Su-24M", 20372.0, 250.0)
    assert executed.count("Radar Elevation Control Down") == 1
    _run_at("MiGHi", "MiG-29A", 37040.0, 8800.0)
    assert executed.count("Radar Elevation Control Up") >= 2


def test_hornet_stt_readback_and_hostile_inverse_gaze() -> None:
    # 1) Hornet STT_RNG_Val (ft -> NM), STT_ALT_Val, Range_caret_line2, Current_AA_Weapon=GUN/7M
    ind_gun = (
        "[IND 3]\nRadar_operating_condition=OPR\nRadar_mode=TWS\nRadarRange_VS_scaleMax=80\n"
        "Current_AA_Weapon=GUN 578\n"
    )
    r_gun = parse_indicators_radar_state(ind_gun)
    assert r_gun["active_weapon"] == "GUN"
    assert r_gun["mode"] == "TWS"
    assert r_gun["range_scale_nm"] == 80
    assert parse_indicators_radar_state("Current_AA_Weapon=AB 2\n")["active_weapon"] == "AIM-120"
    assert parse_indicators_radar_state("Current_AA_Weapon=AC 4\n")["active_weapon"] == "AIM-120"

    ind_stt = (
        "[IND 2]\nSTT_RNG_Val=38385\nSTT_ALT_Val=17552  B\nSTT_RMAX_Val=2.1\n"
        "Range_caret_line2=STT LAR PH\nHUD_AA_TD_box_GO_STT_cue=GOSTT\n"
        "Current_AA_Weapon=7M 6\nMaster_Arm_Status=ARM\n"
    )
    r_stt = parse_indicators_radar_state(ind_stt)
    assert r_stt["locked"] is True
    assert r_stt["go_stt"] is True
    assert r_stt["locked_range_nm"] == pytest.approx(6.3, abs=0.1)
    assert r_stt["locked_rmax_nm"] == pytest.approx(2.1, abs=0.05)
    assert "locked_alt_ft" not in r_stt  # STT_ALT_Val is ownship baro alt, never target alt!
    assert r_stt["active_weapon"] == "AIM-7"
    r_clamp = parse_indicators_radar_state(
        "[IND 2]\nSTT_RNG_Val=99.9\nSTT_ALT_Val=3568 B\nHMD_IN_AA_TD_ALTITUDE:14500.0\n"
    )
    assert "locked_range_nm" not in r_clamp
    assert r_clamp["locked_alt_ft"] == 14500
    fmt = format_radar_state(RadarState(**r_stt))
    assert "TWS SOFT TRACK (GO STT) (6.3 NM, RMAX 2.1 NM)" in fmt
    assert "wpn AIM-7" in fmt
    fmt_hard = format_radar_state(RadarState(**{**r_stt, "go_stt": False, "locked_alt_ft": 500}))
    assert "LOCKED (6.3 NM, RMAX 2.1 NM, 500 ft)" in fmt_hard

    # 2) Hostile-only inverse-weighted gaze excludes friendlies/ground/airfields & favors center
    st_gaze = {
        "flight.gaze.world.1": "FriendlyF14|F-14B|air|friendly|4.0|0.5|15000|420|HOT|100",
        "flight.gaze.world.2": "CoastalSAM|SA-6|ground|hostile|6.0|1.0|100|0||101",
        "flight.gaze.world.3": "Batumi|Airdrome|airfield|neutral|8.0|1.2|50|0||102",
        "flight.gaze.hostile.1": "FarMig|MiG-29A|air|hostile|60.0|0.5|20000|500|HOT|201",
        "flight.gaze.hostile.2": "CloseSu|Su-24M|air|hostile|4.6|2.5|500|480|HOT|202",
        "flight.gaze.hostile.3": "OffAxis|Su-24M|air|hostile|4.0|16.0|500|480|HOT|203",
    }
    hg = world_state._parse_dcs_hostile_gaze(st_gaze)
    assert [c.name for c in hg] == ["CloseSu", "FarMig", "OffAxis"]
    assert all(c.coalition == "hostile" and c.category == "air" for c in hg)

    # _pick_engagement_target picks highest gaze_score on intent="gaze" & ignores stale last name
    spec = radar_spec_for_aircraft("FA-18C_hornet")
    t_far = score_radar_target(
        "FarMig",
        "MiG-29A",
        "201",
        60.0,
        0,
        1,
        12,
        20000,
        15000.0,
        aspect="HOT",
        speed_kt=500,
        from_gaze=True,
        look_deg=0.5,
        spec=spec,
    )
    t_close = score_radar_target(
        "CloseSu",
        "Su-24M",
        "202",
        4.6,
        0,
        2,
        12,
        500,
        15000.0,
        aspect="HOT",
        speed_kt=480,
        from_gaze=True,
        look_deg=2.5,
        spec=spec,
    )
    assert t_close.gaze_score > t_far.gaze_score
    plan_gz = solve_radar_engagement(
        (t_far, t_close),
        RadarState(power="opr", mode="TWS", locked=True),
        intent="gaze",
        has_fox3=False,
        has_fox1=True,
        has_ir=True,
        last_target_name="CloseSu",
        spec=spec,
    )
    assert plan_gz.target is not None
    assert plan_gz.target.name == "CloseSu"
    assert plan_gz.already_on_target is False


def test_truthful_lock_readback_all_tws_time_accel_and_prompt_layout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spec = radar_spec_for_aircraft("FA-18C_hornet")
    t_far = score_radar_target(
        "FarMig",
        "MiG-29A",
        "201",
        28.0,
        0,
        1,
        12,
        20000,
        15000.0,
        aspect="HOT",
        speed_kt=500,
        spec=spec,
    )
    # 1) Truthful lock readback warns on friendly lock & reports actual locked hostile
    contacts = (
        {
            "name": "Barcap1",
            "unit_type": "F-14B",
            "is_friendly": True,
            "range_nm": 14.2,
            "clock": 12,
            "alt_ft": 18000,
            "aspect": "HOT",
            "speed_kt": 420,
        },
        {
            "name": "CloseSu",
            "unit_type": "Su-24M",
            "is_friendly": False,
            "range_nm": 4.6,
            "clock": 12,
            "alt_ft": 500,
            "aspect": "HOT",
            "speed_kt": 480,
        },
    )
    plan_mig = solve_radar_engagement(
        (t_far,),
        RadarState(power="opr", mode="RWS"),
        intent="nearest",
        has_fox3=False,
        has_fox1=True,
        spec=spec,
    )
    out_fr = auto_radar._format_targeting_outcome(
        "acquire",
        plan_mig,
        RadarState(locked=True, locked_range_nm=14.2, locked_alt_ft=18000),
        [],
        contacts,
    )
    assert "WARNING" in out_fr
    assert "friendly F-14B" in out_fr
    out_swap = auto_radar._format_targeting_outcome(
        "acquire",
        plan_mig,
        RadarState(locked=True, locked_range_nm=4.6, locked_alt_ft=500),
        [],
        contacts,
    )
    assert "Locked Su-24M" in out_swap
    assert "instead of MiG-29A" in out_swap
    out_unk = auto_radar._format_targeting_outcome(
        "acquire",
        plan_mig,
        RadarState(locked=True, locked_range_nm=11.0, locked_alt_ft=9000),
        [],
        contacts,
    )
    assert "unidentified contact" in out_unk
    assert "11.0 miles" in out_unk

    # 2) all_tws with Fox-1 Sparrows stays in TWS AUTO without mashing single-target AACQ
    combat_profiles.reset_winchester_state()
    stop = _FastStop()
    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    executed: list[str] = []
    _install_hornet_mock(monkeypatch, executed)
    monkeypatch.setattr(
        world_state,
        "read_live_radar_state",
        lambda *_a, **_k: RadarState(
            power="opr",
            mode="RWS",
            range_scale_nm=80,
            radar_page_visible=True,
            active_weapon="AIM-7",
            master_arm="ARM",
        ),
    )
    snap_tws = TacticalSnapshot(
        session="s-acm",
        model_time_s=30.0,
        own_coalition=2,
        contacts=(
            TacticalContact(
                name="F14Friend", type_name="F-14B", coalition=2, x=15000.0, y=5000.0, z=0.0
            ),
            TacticalContact(
                name="Su1", type_name="Su-24M", coalition=1, x=45000.0, y=2000.0, z=1000.0
            ),
            TacticalContact(
                name="Mig1", type_name="MiG-29A", coalition=1, x=55000.0, y=6000.0, z=-1000.0
            ),
        ),
    )
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (snap_tws, 0.0, 0.0, 0.0)
    )
    out_tws = auto_radar.execute_radar_targeting(
        s_on, action="acquire", intent="all_tws", stop=stop
    )
    assert "TWS searching for MiG-29A" in out_tws
    assert "Sparrows" in out_tws
    assert "Right MDI PB 5" in executed
    assert "Right MDI PB 13" in executed
    assert "Sensor Control Switch - Right" not in executed

    # 3) Time-accel safe tactical.tsv accepts 8x-32x model_time jump when file mtime is fresh
    (tmp_path / "dcsctl").mkdir(exist_ok=True)
    (tmp_path / "dcsctl" / "tactical.tsv").write_text(
        "1\ts-accel\t100.0\t2\t\nC\tSu1\tSu-24M\t1\t10000\t2000\t0\t0\t0\n",
        encoding="utf-8",
    )
    st_acc = {
        "session": "s-accel",
        "model_time": "160.0",
        "flight.self.Position.x": "0",
        "flight.self.Position.z": "0",
        "flight.self.Heading": "0",
    }
    assert world_state._load_fresh_tactical_snapshot(tmp_path, st_acc) is not None

    # 4) Prompt restructuring: <mission_brief> in msg[0], <live_telemetry> after history in msg[-1]
    store = ChatStore(tmp_path / "chat_prompt")
    cid = store.new_chat()
    store.append(cid, "user", "old turn")
    store.append(cid, "assistant", "Locked Su-24M, 64.1 miles.")
    store.append(cid, "user", "lock that guy in front of me")
    sys_raw = (
        sim_assistant.SYSTEM + "\nLive aircraft: FA-18C_hornet (session s1).\n"
        "<mission_brief>\nDefend CVN-74.\n</mission_brief>\n"
        '<live_telemetry clock="wall 02:45:00 | sim 200.0s | tac_age 0.2s">\n'
        "Flight state: AIRBORNE, 410 kt IAS.\n"
        "Looking at (hostile air): Su-24M (hostile, 4.6 NM, 2.5 deg off gaze)\n"
        "</live_telemetry>\nInstalled commands:\n- c1: Select Sparrow"
    )
    msgs = sim_assistant._build_turn_messages(store, cid, sys_raw, "lock that guy in front of me")
    assert "DESTRUCTIVE SAFETY" in msgs[0]["content"]
    assert "<mission_brief>" in msgs[0]["content"]
    assert "<live_telemetry" not in msgs[0]["content"]
    assert msgs[1]["content"] == "old turn"
    assert msgs[2]["content"] == "Locked Su-24M, 64.1 miles."
    assert msgs[-1]["role"] == "user"
    assert msgs[-1]["content"].startswith('<live_telemetry clock="wall 02:45:00')
    assert msgs[-1]["content"].endswith("Pilot: lock that guy in front of me")


def test_hornet_gostt_upgrade_and_wez_readback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    combat_profiles.reset_winchester_state()
    stop = _FastStop()
    s_on = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))
    executed: list[str] = []
    _install_hornet_mock(monkeypatch, executed)
    spec = radar_spec_for_aircraft("FA-18C_hornet")
    cprof = combat_profiles.combat_profile_for("FA-18C_hornet")
    assert cprof is not None

    # 1) Live Hornet soft TWS track (GOSTT) with AIM-7 upgrades to hard STT via AACQ
    t_bvr = score_radar_target(
        "Su1",
        "Su-24M",
        "301",
        16.0,
        0,
        2,
        12,
        500,
        5000.0,
        aspect="HOT",
        speed_kt=480,
        spec=spec,
    )
    st_soft = RadarState(
        power="opr",
        mode="TWS",
        range_scale_nm=40,
        radar_page_visible=True,
        locked=True,
        go_stt=True,
        locked_target_id="301",
        active_weapon="AIM-7",
        master_arm="ARM",
    )
    plan_soft = solve_radar_engagement(
        (t_bvr,), st_soft, intent="nearest", has_fox3=False, has_fox1=True, spec=spec
    )
    assert plan_soft.already_on_target is True
    rc_already = auto_radar._RadarExecCtx(
        settings=s_on,
        profile=tmp_path,
        aircraft="FA-18C_hornet",
        session="s-gostt",
        cprof=cprof,
        spec=spec,
        before=st_soft,
        plan=plan_soft,
        stores="4xAIM-7M",
        stop=stop,
        is_live=False,
    )
    assert auto_radar._acquire_with_plan(rc_already) == ["STT Upgrade"]
    assert "Sensor Control Switch - Right" in executed

    # Non-already_on_target TWS soft track with Fox-1 also triggers AACQ hard lock
    executed.clear()
    rc_tws = auto_radar._RadarExecCtx(
        settings=s_on,
        profile=tmp_path,
        aircraft="FA-18C_hornet",
        session="s-gostt",
        cprof=cprof,
        spec=spec,
        before=st_soft.model_copy(update={"locked_target_id": ""}),
        plan=plan_soft.model_copy(update={"already_on_target": False, "desired_mode": "TWS"}),
        stores="4xAIM-7M",
        stop=stop,
        is_live=False,
    )
    assert auto_radar._acquire_with_plan(rc_tws) == ["STT Lock"]
    assert "Sensor Control Switch - Right" in executed

    # 2) _wait_settled_radar_state polls until go_stt clears when want_stt=True
    st_hard = st_soft.model_copy(update={"go_stt": False, "shoot_cue": True})
    seq = iter([st_soft, st_hard])
    monkeypatch.setattr(world_state, "read_live_radar_state", lambda _p: next(seq, st_hard))
    settled = auto_radar._wait_settled_radar_state(tmp_path, True, "acquire", stop, want_stt=True)
    assert settled.go_stt is False
    assert settled.shoot_cue is True

    # 3) _format_targeting_outcome reports TWS soft track warning + weapon + RMAX WEZ cleanly
    contacts = (
        {
            "name": "Su1",
            "unit_type": "Su-24M",
            "is_friendly": False,
            "range_nm": 4.0,
            "clock": 12,
            "alt_ft": 200,
            "aspect": "DRAGGING",
            "speed_kt": 580,
        },
    )
    out_soft = auto_radar._format_targeting_outcome(
        "acquire",
        plan_soft,
        RadarState(
            locked=True,
            go_stt=True,
            locked_range_nm=4.0,
            locked_rmax_nm=2.1,
            active_weapon="AIM-7",
        ),
        [],
        contacts,
    )
    assert out_soft.startswith("TWS tracking Su-24M")
    assert "AIM-7 ready; TWS soft track — needs STT for Sparrow." in out_soft

    out_rmax = auto_radar._format_targeting_outcome(
        "acquire",
        plan_soft,
        RadarState(
            locked=True,
            go_stt=False,
            locked_range_nm=4.0,
            locked_rmax_nm=2.1,
            active_weapon="AIM-7",
        ),
        [],
        contacts,
    )
    assert out_rmax.startswith("Locked Su-24M")
    assert "AIM-7 ready; outside 2.1 mi RMAX — close in." in out_rmax

    out_shoot = auto_radar._format_targeting_outcome(
        "acquire",
        plan_soft,
        RadarState(
            locked=True,
            go_stt=False,
            shoot_cue=True,
            locked_range_nm=4.0,
            locked_rmax_nm=2.1,
            active_weapon="AIM-7",
        ),
        [],
        contacts,
    )
    assert out_shoot.startswith("Shoot cue! Locked Su-24M")
    assert "RMAX" not in out_shoot

    # 4) world_state._parse_dcs_radar_state propagates go_stt and locked_rmax_nm from indicators
    ind_dir = tmp_path / "dcsctl"
    ind_dir.mkdir(exist_ok=True)
    (ind_dir / "indicators.txt").write_text(
        "session=s-w\n[IND 2]\nSTT_RNG_Val=24120\nSTT_RMAX_Val=2.1\n"
        "HUD_AA_TD_box_GO_STT_cue=GOSTT\nCurrent_AA_Weapon=7M 4\n",
        encoding="utf-8",
    )
    rs = world_state._parse_dcs_radar_state(tmp_path, {"session": "s-w"}, {})
    assert rs.go_stt is True
    assert rs.locked_rmax_nm == pytest.approx(2.1, abs=0.05)
    assert rs.locked_range_nm == pytest.approx(4.0, abs=0.1)
    assert rs.locked_alt_ft is None


def test_cross_module_indicator_parsers_and_gaze_pin() -> None:
    # avSimpleRadar (F-5E-3_FC): 0=off, 1=RWS, 2=ACQ (never TWS!), 3=STT
    assert parse_indicators_radar_state("[PARAMS]\nRADAR_MODE:0.000000\n")["power"] == "off"
    r_acq = parse_indicators_radar_state("[PARAMS]\nRADAR_MODE:2.000000\n")
    assert r_acq["power"] == "opr"
    assert r_acq["mode"] == "ACQ"
    assert "locked" not in r_acq
    r_stt = parse_indicators_radar_state(
        "[PARAMS]\nRADAR_MODE:3.000000\nRADAR_STT_FRIENDLY:1.000000\n"
    )
    assert r_stt["mode"] == "STT"
    assert r_stt["locked"] is True
    assert r_stt["locked_friendly"] is True

    # F-14B TID_tgt_1..24 counted as radar tracks, 25+ static symbols excluded
    r_f14 = parse_indicators_radar_state(
        "[IND 4]\nTID_tgt_1=a\nTID_tgt_2=b\nTID_tgt_25=c\nTID_tgt_26=d\nTID_RADEXT_UPPER=31\n"
    )
    assert r_f14["track_count"] == 2
    assert r_f14["power"] == "opr"

    # F-16C [IND 4] FCR range preserved before [IND 5] HSD; 4 MRM -> A/A; F042.1 -> locked
    r_f16 = parse_indicators_radar_state(
        "[IND 1]\nHUD_Window8_MasterMode=4 MRM\nHUD_Window10_SlantRange=F042.1\n"
        "[IND 4]\nRange_Scale_Value_Outlined=80\nRange_Scale_Value=80\nTWS Table. Root=TWS\n"
        "[IND 5]\nRange_Scale_Value=60\n"
    )
    assert r_f16["master_mode"] == "A/A"
    assert r_f16["mode"] == "TWS"
    assert r_f16["range_scale_nm"] == 80
    assert r_f16["locked"] is True
    assert r_f16["locked_range_nm"] == pytest.approx(42.1)

    # WorldEngine PTT-onset gaze snapshot pin
    eng = world_state.WorldEngine()
    eng.pin_gaze_snapshot(ttl_s=5.0)
    assert eng.pinned_hostile_gaze() == ()
