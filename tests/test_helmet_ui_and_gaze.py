# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests targeting 100% branch coverage for helmet_ui, gaze, and helmet_overlay."""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

from dcsctl.adapters import helmet_overlay
from dcsctl.adapters.helmet_overlay import (
    DEFAULT_HALO_MASK_PATH,
    HelmetOverlay,
    _decode_png_luminance,
    _default_backend,
    _NullLayeredBackend,
    _paeth_predictor,
    _unfilter_scanlines,
    load_halo_mask,
    render_halo_bgra,
)
from dcsctl.core.gaze import (
    CameraPose,
    OneEuroFilterState,
    SwitchGazeTarget,
    WorldGazeCandidate,
    format_gaze_context,
    is_inside_cockpit,
    one_euro_step,
    pick_gazed_switch,
    project_to_screen,
    ray_angle_deg,
    world_to_cockpit_local,
)
from dcsctl.core.helmet_ui import (
    ALERT_RGB,
    NEUTRAL_RGB,
    VOICE_RGB,
    WARN_RGB,
    HaloTransitionState,
    HaloVisual,
    HelmetUiInputs,
    compute_halo_visual,
    is_halo_visible,
    step_halo_transition,
)


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _build_png(
    width: int,
    height: int,
    color_type: int,
    scanlines: bytes,
    *,
    bit_depth: int = 8,
    interlace: int = 0,
    extra_chunks: list[tuple[bytes, bytes]] | None = None,
) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, interlace)
    parts = [b"\x89PNG\r\n\x1a\n", _png_chunk(b"IHDR", ihdr)]
    if extra_chunks:
        for tag, payload in extra_chunks:
            parts.append(_png_chunk(tag, payload))
    parts.append(_png_chunk(b"IDAT", zlib.compress(scanlines)))
    parts.append(_png_chunk(b"IEND", b""))
    return b"".join(parts)


class _FakeLayeredBackend:
    def __init__(
        self,
        *,
        hwnd_to_return: int = 42,
        rect: tuple[int, int, int, int] | None = (100, 50, 1920, 1080),
        update_ok: bool = True,
    ) -> None:
        self.hwnd_to_return = hwnd_to_return
        self.rect = rect
        self.update_ok = update_ok
        self.created: list[tuple[int, int]] = []
        self.updates: list[tuple[int, tuple[int, int, int, int], int]] = []
        self.shows: list[tuple[int, bool]] = []
        self.destroyed: list[int] = []

    def create_window(self, width: int, height: int) -> int:
        self.created.append((width, height))
        return self.hwnd_to_return

    def foreground_client_rect(
        self, sim_processes: tuple[str, ...]
    ) -> tuple[int, int, int, int] | None:
        _ = sim_processes
        return self.rect

    def update_layered(self, hwnd: int, rect: tuple[int, int, int, int], bgra: bytes) -> bool:
        self.updates.append((hwnd, rect, len(bgra)))
        return self.update_ok

    def show_window(self, hwnd: int, visible: bool) -> None:
        self.shows.append((hwnd, visible))

    def destroy_window(self, hwnd: int) -> None:
        self.destroyed.append(hwnd)


# ---------------------------------------------------------------------------
# dcsctl.core.helmet_ui
# ---------------------------------------------------------------------------


def test_helmet_ui_visibility_and_priority_states() -> None:
    visible_base = HelmetUiInputs(sim_foreground=True, in_simulation=True, in_cockpit=True)
    assert is_halo_visible(visible_base) is True
    assert is_halo_visible(visible_base.model_copy(update={"enabled": False})) is False
    assert is_halo_visible(visible_base.model_copy(update={"sim_foreground": False})) is False
    assert is_halo_visible(visible_base.model_copy(update={"in_simulation": False})) is False
    assert is_halo_visible(visible_base.model_copy(update={"in_cockpit": False})) is False
    assert is_halo_visible(visible_base.model_copy(update={"menu_open": True})) is False

    hidden = compute_halo_visual(HelmetUiInputs())
    assert hidden.visible is False
    assert hidden.state == "hidden"
    assert hidden.rgb == NEUTRAL_RGB
    assert hidden.opacity == 0.0

    neutral = compute_halo_visual(visible_base)
    assert neutral.visible is True
    assert neutral.state == "neutral"
    assert neutral.rgb == NEUTRAL_RGB
    assert math.isclose(neutral.opacity, 0.12, abs_tol=1e-6)

    voice_low = compute_halo_visual(
        visible_base.model_copy(update={"voice_active": True, "voice_rms": -0.5})
    )
    voice_mid = compute_halo_visual(
        visible_base.model_copy(update={"voice_active": True, "voice_rms": 0.5})
    )
    voice_high = compute_halo_visual(
        visible_base.model_copy(update={"voice_active": True, "voice_rms": 2.0})
    )
    assert voice_low.state == "voice"
    assert voice_low.rgb == VOICE_RGB
    assert math.isclose(voice_low.opacity, 0.12, abs_tol=1e-6)
    assert math.isclose(voice_mid.opacity, 0.15, abs_tol=1e-6)
    assert math.isclose(voice_high.opacity, 0.18, abs_tol=1e-6)

    warn_trough = compute_halo_visual(
        visible_base.model_copy(update={"caution_warn": True, "voice_active": True, "now_s": 0.0})
    )
    warn_peak = compute_halo_visual(
        visible_base.model_copy(update={"caution_warn": True, "now_s": 0.5 / 0.6})
    )
    assert warn_trough.state == "warn"
    assert warn_trough.rgb == WARN_RGB
    assert math.isclose(warn_trough.opacity, 0.0, abs_tol=1e-6)
    assert math.isclose(warn_peak.opacity, 0.16, abs_tol=1e-6)

    alert_launch_zero = compute_halo_visual(
        visible_base.model_copy(update={"missile_launch": True, "now_s": 0.0})
    )
    alert_launch = compute_halo_visual(
        visible_base.model_copy(
            update={"missile_launch": True, "caution_warn": True, "now_s": 0.5 / 1.8}
        )
    )
    alert_lock = compute_halo_visual(
        visible_base.model_copy(update={"radar_lock": True, "now_s": 0.0})
    )
    alert_gaze = compute_halo_visual(
        visible_base.model_copy(update={"hostile_in_gaze": True, "now_s": 0.5 / 1.0})
    )
    assert alert_launch.state == "alert"
    assert alert_launch.rgb == ALERT_RGB
    assert math.isclose(alert_launch_zero.opacity, 0.0, abs_tol=1e-6)
    assert math.isclose(alert_launch.opacity, 0.20, abs_tol=1e-6)
    assert alert_lock.state == "alert"
    assert math.isclose(alert_lock.opacity, 0.0, abs_tol=1e-6)
    assert alert_gaze.state == "alert"
    assert math.isclose(alert_gaze.opacity, 0.18, abs_tol=1e-6)
    for rgb in (NEUTRAL_RGB, VOICE_RGB, WARN_RGB, ALERT_RGB):
        assert not (rgb[1] > rgb[0] + 20 and rgb[1] > rgb[2] + 20)


def test_halo_gentle_fade_transition() -> None:
    neu = HaloVisual(visible=True, state="neutral", rgb=NEUTRAL_RGB, opacity=0.08)
    alrt = HaloVisual(visible=True, state="alert", rgb=ALERT_RGB, opacity=0.20)
    warn = HaloVisual(visible=True, state="warn", rgb=WARN_RGB, opacity=0.16)
    hid = HaloVisual(visible=False, state="hidden", rgb=NEUTRAL_RGB, opacity=0.0)

    # Entering cockpit fades smoothly in from 0 over 0.25 s (second half of 0.5 s).
    v0, st = step_halo_transition(HaloTransitionState(), neu, 0.0, 0.5)
    assert v0.visible is True
    assert v0.state == "neutral"
    assert math.isclose(v0.opacity, 0.0, abs_tol=1e-6)
    v_in, st = step_halo_transition(st, neu, 0.25, 0.5)
    assert v_in.state == "neutral"
    assert math.isclose(v_in.opacity, 0.08, abs_tol=1e-6)
    assert st.progress == 1.0

    # Color change fades old color to 0 over 0.25 s, then fades new color in over 0.25 s.
    v_out, st = step_halo_transition(st, alrt, 0.125, 0.5)
    assert v_out.state == "neutral"
    assert v_out.rgb == NEUTRAL_RGB
    assert math.isclose(v_out.opacity, 0.04, abs_tol=1e-6)

    v_zero, st = step_halo_transition(st, alrt, 0.125, 0.5)
    assert v_zero.state == "alert"
    assert v_zero.rgb == ALERT_RGB
    assert math.isclose(v_zero.opacity, 0.0, abs_tol=1e-6)

    v_mid, st = step_halo_transition(st, alrt, 0.125, 0.5)
    assert v_mid.state == "alert"
    assert math.isclose(v_mid.opacity, 0.10, abs_tol=1e-6)

    v_done, st = step_halo_transition(st, alrt, 0.125, 0.5)
    assert v_done.state == "alert"
    assert math.isclose(v_done.opacity, 0.20, abs_tol=1e-6)
    assert st.progress == 1.0

    # Changing color when current opacity is already 0 skips straight to fade-in.
    st_zero = st.model_copy(update={"shown_opacity": 0.0})
    v_skip, st_skip = step_halo_transition(st_zero, warn, 0.125, 0.5)
    assert v_skip.state == "warn"
    assert v_skip.rgb == WARN_RGB
    assert math.isclose(v_skip.opacity, 0.08, abs_tol=1e-6)
    assert math.isclose(st_skip.progress, 0.75, abs_tol=1e-6)

    # RGB-only change with same state also triggers gentle transition.
    alt_warn = HaloVisual(visible=True, state="warn", rgb=(255, 190, 50), opacity=0.16)
    v_rgb, _ = step_halo_transition(st, alt_warn, 0.125, 0.5)
    assert v_rgb.rgb == ALERT_RGB
    assert math.isclose(v_rgb.opacity, 0.10, abs_tol=1e-6)

    # Menu / F2 hides immediately (never lingers).
    v_hid, st_hid = step_halo_transition(st, hid, 0.01, 0.5)
    assert v_hid.visible is False
    assert v_hid.opacity == 0.0
    assert st_hid.shown_state == "hidden"

    # Non-positive duration snaps immediately.
    v_snap, st_snap = step_halo_transition(st_hid, alrt, 0.01, 0.0)
    assert v_snap == alrt
    assert st_snap.progress == 1.0


# ---------------------------------------------------------------------------
# dcsctl.core.gaze
# ---------------------------------------------------------------------------


def test_one_euro_filter_behavior() -> None:
    v0, s0 = one_euro_step(OneEuroFilterState(), 5.0, 0.016)
    assert v0 == 5.0
    assert s0.initialized is True
    assert s0.x_prev == 5.0
    assert s0.dx_prev == 0.0

    vz, sz = one_euro_step(s0, 99.0, 0.0)
    assert vz == 5.0
    assert sz == s0
    vn, sn = one_euro_step(s0, 99.0, -0.1)
    assert vn == 5.0
    assert sn == s0

    v_slow, _ = one_euro_step(s0, 5.2, 0.016)
    v_fast, s_fast = one_euro_step(s0, 55.0, 0.016)
    assert 5.0 < v_slow < 5.2
    assert (v_fast - 5.0) / 50.0 > (v_slow - 5.0) / 0.2
    assert s_fast.dx_prev > 0.0


def test_world_to_cockpit_local_and_inside_cockpit() -> None:
    eye, lx, ly, lz = world_to_cockpit_local(CameraPose(px=1.0, py=2.0, pz=3.0))
    assert eye == (1.0, 2.0, 3.0)
    assert lx == (1.0, 0.0, 0.0)
    assert ly == (0.0, 1.0, 0.0)
    assert lz == (0.0, 0.0, 1.0)

    pose_east = CameraPose(
        px=100.0,
        py=50.0,
        pz=202.0,
        self_x=100.0,
        self_y=50.0,
        self_z=200.0,
        heading_rad=math.pi / 2.0,
        xx=0.0,
        xy=0.0,
        xz=1.0,
        yx=0.0,
        yy=1.0,
        yz=0.0,
        zx=-1.0,
        zy=0.0,
        zz=0.0,
    )
    e2, x2, y2, z2 = world_to_cockpit_local(pose_east)
    assert math.isclose(e2[0], 2.0, abs_tol=1e-6)
    assert math.isclose(e2[1], 0.0, abs_tol=1e-6)
    assert math.isclose(e2[2], 0.0, abs_tol=1e-6)
    assert math.isclose(x2[0], 1.0, abs_tol=1e-6)
    assert math.isclose(y2[1], 1.0, abs_tol=1e-6)
    assert math.isclose(z2[2], 1.0, abs_tol=1e-6)

    pose_pitch = CameraPose(px=-1.0, py=3.0, pz=0.5, pitch_rad=math.pi / 2.0)
    ep, _, _, _ = world_to_cockpit_local(pose_pitch)
    assert math.isclose(ep[0], 3.0, abs_tol=1e-6)
    assert math.isclose(ep[1], 1.0, abs_tol=1e-6)
    assert math.isclose(ep[2], 0.5, abs_tol=1e-6)

    pose_bank = CameraPose(px=0.5, py=-2.0, pz=1.5, bank_rad=math.pi / 2.0)
    eb, _, _, _ = world_to_cockpit_local(pose_bank)
    assert math.isclose(eb[0], 0.5, abs_tol=1e-6)
    assert math.isclose(eb[1], 1.5, abs_tol=1e-6)
    assert math.isclose(eb[2], 2.0, abs_tol=1e-6)

    assert is_inside_cockpit(pose_east, (2.0, 0.0, 0.0)) is True
    assert is_inside_cockpit(pose_east, (3.5, 0.0, 0.0), max_dist_m=1.5) is True
    assert is_inside_cockpit(pose_east, (5.0, 0.0, 0.0), max_dist_m=1.5) is False


def test_ray_angle_and_pick_gazed_switch_hysteresis() -> None:
    assert math.isclose(
        ray_angle_deg((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (5.0, 0.0, 0.0)), 0.0, abs_tol=1e-6
    )
    assert math.isclose(
        ray_angle_deg((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 2.0, 0.0)), 90.0, abs_tol=1e-6
    )
    assert math.isclose(
        ray_angle_deg((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (-2.0, 0.0, 0.0)), 180.0, abs_tol=1e-6
    )
    assert ray_angle_deg((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)) == 180.0
    assert ray_angle_deg((1.0, 1.0, 1.0), (1.0, 0.0, 0.0), (1.0, 1.0, 1.0)) == 180.0

    sw_a = SwitchGazeTarget(
        connector="SW_A", device_id=1, command_id=3001, hint="Master Arm", cx=1.0, cy=0.0, cz=0.0
    )
    sw_b = SwitchGazeTarget(
        connector="SW_B",
        device_id=1,
        command_id=3002,
        hint="Gear",
        cx=math.cos(math.radians(4.0)),
        cy=0.0,
        cz=math.sin(math.radians(4.0)),
    )
    eye = (0.0, 0.0, 0.0)
    assert pick_gazed_switch(eye, (1.0, 0.0, 0.0), ()) is None

    dir_b = (math.cos(math.radians(4.0)), 0.0, math.sin(math.radians(4.0)))
    hit_b = pick_gazed_switch(eye, dir_b, (sw_a, sw_b))
    assert hit_b is not None
    assert hit_b.connector == "SW_B"
    assert hit_b.look_deg < 0.01

    dir_hold = (math.cos(math.radians(3.8)), 0.0, -math.sin(math.radians(3.8)))
    assert pick_gazed_switch(eye, dir_hold, (sw_a, sw_b)) is None
    held = pick_gazed_switch(eye, dir_hold, (sw_a, sw_b), current_connector="SW_A")
    assert held is not None
    assert held.connector == "SW_A"
    assert math.isclose(held.look_deg, 3.8, abs_tol=0.05)

    dir_far = (math.cos(math.radians(6.0)), 0.0, -math.sin(math.radians(6.0)))
    assert pick_gazed_switch(eye, dir_far, (sw_a, sw_b), current_connector="SW_A") is None

    dir_mid = (math.cos(math.radians(2.2)), 0.0, math.sin(math.radians(2.2)))
    stay = pick_gazed_switch(eye, dir_mid, (sw_a, sw_b), current_connector="SW_A")
    assert stay is not None
    assert stay.connector == "SW_A"

    dir_chal = (math.cos(math.radians(2.8)), 0.0, math.sin(math.radians(2.8)))
    switched = pick_gazed_switch(eye, dir_chal, (sw_a, sw_b), current_connector="SW_A")
    assert switched is not None
    assert switched.connector == "SW_B"

    dir_gest = (math.cos(math.radians(10.0)), 0.0, math.sin(math.radians(10.0)))
    locked = pick_gazed_switch(
        eye, dir_gest, (sw_a, sw_b), current_connector="SW_A", gesture_locked=True
    )
    assert locked is not None
    assert locked.connector == "SW_A"

    dir_break = (math.cos(math.radians(15.0)), 0.0, math.sin(math.radians(15.0)))
    assert (
        pick_gazed_switch(
            eye, dir_break, (sw_a, sw_b), current_connector="SW_A", gesture_locked=True
        )
        is None
    )

    acq = pick_gazed_switch(eye, (1.0, 0.0, 0.0), (sw_a, sw_b), current_connector="MISSING")
    assert acq is not None
    assert acq.connector == "SW_A"


def test_project_to_screen_and_format_gaze_context() -> None:
    eye = (0.0, 0.0, 0.0)
    fwd = (1.0, 0.0, 0.0)
    up = (0.0, 1.0, 0.0)
    right = (0.0, 0.0, 1.0)

    assert project_to_screen((1.0, 0.0, 0.0), eye, fwd, up, right, 90.0, 0, 1080) is None
    assert project_to_screen((1.0, 0.0, 0.0), eye, fwd, up, right, 90.0, 1920, 0) is None
    assert project_to_screen((1.0, 0.0, 0.0), eye, fwd, up, right, 0.0, 1920, 1080) is None
    assert project_to_screen((1.0, 0.0, 0.0), eye, fwd, up, right, 180.0, 1920, 1080) is None
    assert project_to_screen((-1.0, 0.0, 0.0), eye, fwd, up, right, 90.0, 1920, 1080) is None
    assert project_to_screen((0.005, 0.0, 0.0), eye, fwd, up, right, 90.0, 1920, 1080) is None

    center = project_to_screen((2.0, 0.0, 0.0), eye, fwd, up, right, 90.0, 1920, 1080)
    assert center is not None
    assert math.isclose(center[0], 960.0, abs_tol=1e-6)
    assert math.isclose(center[1], 540.0, abs_tol=1e-6)

    ur = project_to_screen((1.0, 0.25, 0.5), eye, fwd, up, right, 90.0, 1000, 1000)
    assert ur is not None
    assert math.isclose(ur[0], 750.0, abs_tol=1e-6)
    assert math.isclose(ur[1], 375.0, abs_tol=1e-6)

    assert project_to_screen((1.0, 0.0, -2.0), eye, fwd, up, right, 90.0, 1000, 1000) is None
    assert project_to_screen((1.0, 0.0, 2.0), eye, fwd, up, right, 90.0, 1000, 1000) is None
    assert project_to_screen((1.0, 2.0, 0.0), eye, fwd, up, right, 90.0, 1000, 1000) is None
    assert project_to_screen((1.0, -2.0, 0.0), eye, fwd, up, right, 90.0, 1000, 1000) is None

    assert format_gaze_context(()) == ""

    w_full = WorldGazeCandidate(
        name="Aerial-1",
        unit_type="MiG-23MLD",
        coalition="hostile",
        range_nm=8.4,
        look_deg=2.1,
        alt_ft=22000.0,
        aspect="HOT",
        speed_kt=460.0,
    )
    w_aspect_only = WorldGazeCandidate(
        name="Batumi",
        unit_type="",
        category="airfield",
        coalition="friendly",
        range_nm=12.0,
        look_deg=1.0,
        aspect="BEAM",
    )
    w_speed_only = WorldGazeCandidate(
        name="",
        unit_type="",
        coalition="neutral",
        range_nm=5.0,
        look_deg=3.0,
        speed_kt=120.0,
    )
    w_minimal = WorldGazeCandidate(
        name="Truck",
        unit_type="Ural",
        category="ground",
        coalition="hostile",
        range_nm=2.0,
        look_deg=4.0,
    )
    sw = SwitchGazeTarget(
        connector="SW_MA",
        device_id=1,
        command_id=3001,
        hint="Master Arm Switch",
        look_deg=1.4,
    )
    sw_no_hint = SwitchGazeTarget(
        connector="SW_FALLBACK",
        device_id=1,
        command_id=3002,
        hint="",
        look_deg=0.5,
    )

    assert (
        format_gaze_context((w_full,))
        == "Looking at: MiG-23MLD (hostile, 8.4 NM, 2.1 deg off gaze, 22,000 ft, HOT 460 kt)"
    )
    multi = format_gaze_context((w_full, w_aspect_only, w_speed_only, w_minimal))
    assert "Batumi (friendly, 12.0 NM, 1.0 deg off gaze, BEAM)" in multi
    assert "contact (neutral, 5.0 NM, 3.0 deg off gaze, 120 kt)" in multi
    assert "Ural" not in multi
    assert (
        format_gaze_context((w_minimal,)) == "Looking at: Ural (hostile, 2.0 NM, 4.0 deg off gaze)"
    )
    assert (
        format_gaze_context((), sw)
        == "Looking at: Cockpit switch: Master Arm Switch (1.4 deg off gaze)"
    )
    assert (
        format_gaze_context((), sw_no_hint)
        == "Looking at: Cockpit switch: SW_FALLBACK (0.5 deg off gaze)"
    )
    both = format_gaze_context((w_full,), sw)
    assert both == (
        "Looking at: MiG-23MLD (hostile, 8.4 NM, 2.1 deg off gaze, 22,000 ft, HOT 460 kt). "
        "Cockpit switch: Master Arm Switch (1.4 deg off gaze)"
    )


# ---------------------------------------------------------------------------
# dcsctl.adapters.helmet_overlay (PNG decoder, BGRA renderer, HelmetOverlay)
# ---------------------------------------------------------------------------


def test_png_decoder_filters_and_color_types() -> None:
    assert _paeth_predictor(10, 50, 50) == 10
    assert _paeth_predictor(50, 10, 50) == 10
    assert _paeth_predictor(10, 20, 15) == 15

    assert _unfilter_scanlines(b"\x00", 2, 2, 1) is None
    assert _unfilter_scanlines(b"\x05\x00\x00", 2, 1, 1) is None

    scanlines = b"".join(
        [
            bytes([0, 10, 20]),
            bytes([1, 10, 10]),
            bytes([2, 5, 5]),
            bytes([3, 10, 10]),
            bytes([4, 1, 2]),
        ]
    )
    decoded = _unfilter_scanlines(scanlines, 2, 5, 1)
    assert decoded is not None
    assert decoded.shape == (5, 2, 1)
    assert list(decoded[1, :, 0]) == [10, 20]
    assert list(decoded[2, :, 0]) == [15, 25]
    assert list(decoded[3, :, 0]) == [17, 31]

    png_g = _build_png(2, 1, 0, bytes([0, 0, 255]), extra_chunks=[(b"tEXt", b"Comment\x00halo")])
    m_g = _decode_png_luminance(png_g)
    assert m_g is not None
    assert m_g.shape == (1, 2)
    assert m_g[0, 0] == 0.0
    assert math.isclose(float(m_g[0, 1]), 1.0, abs_tol=1e-5)

    m_rgb = _decode_png_luminance(_build_png(1, 1, 2, bytes([0, 255, 255, 255])))
    assert m_rgb is not None
    assert math.isclose(float(m_rgb[0, 0]), 1.0, abs_tol=1e-4)

    m_ga = _decode_png_luminance(_build_png(1, 1, 4, bytes([0, 255, 128])))
    assert m_ga is not None
    assert math.isclose(float(m_ga[0, 0]), 128 / 255.0, abs_tol=1e-3)

    m_rgba = _decode_png_luminance(_build_png(1, 1, 6, bytes([0, 255, 255, 255, 128])))
    assert m_rgba is not None
    assert math.isclose(float(m_rgba[0, 0]), 128 / 255.0, abs_tol=1e-3)


def test_png_decoder_errors_and_bundled_mask(tmp_path: Path) -> None:
    assert _decode_png_luminance(b"short") is None
    assert _decode_png_luminance(b"X" * 40) is None
    assert (
        _decode_png_luminance(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 99) + b"IHDR" + b"0" * 30)
        is None
    )
    assert (
        _decode_png_luminance(
            b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", b"1234") + _png_chunk(b"IEND", b"")
        )
        is None
    )
    assert _decode_png_luminance(_build_png(1, 1, 0, bytes([0, 0]), bit_depth=16)) is None
    assert _decode_png_luminance(_build_png(1, 1, 3, bytes([0, 0]))) is None
    assert _decode_png_luminance(_build_png(1, 1, 0, bytes([0, 0]), interlace=1)) is None
    assert (
        _decode_png_luminance(b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IEND", b"") + b"\x00" * 20)
        is None
    )
    assert (
        _decode_png_luminance(
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + _png_chunk(b"IEND", b"")
        )
        is None
    )
    assert (
        _decode_png_luminance(
            b"\x89PNG\r\n\x1a\n" + _png_chunk(b"tEXt", b"hello_world_no_iend_here")
        )
        is None
    )
    assert (
        _decode_png_luminance(
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + _png_chunk(b"IDAT", b"not-zlib")
            + _png_chunk(b"IEND", b"")
        )
        is None
    )
    assert _decode_png_luminance(_build_png(2, 2, 0, b"\x00\x00")) is None

    bundled = load_halo_mask(DEFAULT_HALO_MASK_PATH)
    assert bundled.shape == (500, 500)
    assert bundled.dtype == np.float32
    assert float(bundled.min()) == 0.0
    assert math.isclose(float(bundled.max()), 1.0, abs_tol=1e-4)
    assert float(bundled[0, 0]) == 0.0
    assert float(bundled[250, 250]) == 0.0

    missing_mask = load_halo_mask(tmp_path / "does_not_exist.png")
    assert missing_mask.shape == (500, 500)
    assert float(missing_mask[0, 0]) == 0.0
    assert float(missing_mask.max()) > 0.99

    corrupt_path = tmp_path / "bad.png"
    corrupt_path.write_bytes(b"corrupt")
    corrupt_mask = load_halo_mask(corrupt_path)
    assert corrupt_mask.shape == (500, 500)


def test_render_halo_bgra_premultiplied() -> None:
    mask = np.array([[0.0, 0.5], [1.0, 2.0]], dtype=np.float32)
    zero_buf = render_halo_bgra(mask, (255, 128, 64), 0.0)
    assert zero_buf == bytes(16)

    buf = render_halo_bgra(mask, (255, 128, 0), 0.5)
    arr = np.frombuffer(buf, dtype=np.uint8).reshape(2, 2, 4)
    assert list(arr[0, 0]) == [0, 0, 0, 0]
    assert list(arr[1, 0]) == [0, 64, 128, 128]
    assert list(arr[1, 1]) == list(arr[1, 0])
    assert np.all(arr[:, :, 0] <= arr[:, :, 3])
    assert np.all(arr[:, :, 1] <= arr[:, :, 3])
    assert np.all(arr[:, :, 2] <= arr[:, :, 3])


def test_null_backend_and_default_backend_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    null_be = _NullLayeredBackend()
    assert null_be.create_window(500, 500) == 0
    assert null_be.foreground_client_rect(("dcs.exe",)) is None
    assert null_be.update_layered(1, (0, 0, 500, 500), b"") is False
    null_be.show_window(1, True)
    null_be.destroy_window(1)

    monkeypatch.setattr(sys, "platform", "linux")
    assert isinstance(_default_backend(), _NullLayeredBackend)

    monkeypatch.setattr(sys, "platform", "win32")

    class _BoomBackend:
        def __init__(self) -> None:
            raise OSError("win32 unavailable")

    monkeypatch.setattr(helmet_overlay, "_Win32LayeredBackend", _BoomBackend)
    assert isinstance(_default_backend(), _NullLayeredBackend)

    sentinel = _FakeLayeredBackend()
    monkeypatch.setattr(helmet_overlay, "_Win32LayeredBackend", lambda: sentinel)
    assert _default_backend() is sentinel


def test_helmet_overlay_render_and_deduplication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tiny_png = tmp_path / "mask.png"
    tiny_png.write_bytes(_build_png(4, 4, 0, b"".join(b"\x00\x00\xff\xff\x00" for _ in range(4))))

    monkeypatch.setattr(helmet_overlay, "_default_backend", _NullLayeredBackend)
    ov_default = HelmetOverlay(mask_path=tiny_png)
    assert ov_default.size == (4, 4)
    assert ov_default.enabled is True
    assert ov_default.visible is False
    assert ov_default.is_sim_foreground() is False
    assert ov_default.last_rect is None
    ov_default.close()

    be = _FakeLayeredBackend(hwnd_to_return=99, rect=(100, 50, 1004, 504))
    ov = HelmetOverlay(mask_path=tiny_png, backend=be)
    assert ov.is_sim_foreground() is True
    assert ov.last_rect == (100, 50, 1004, 504)

    vis = compute_halo_visual(
        HelmetUiInputs(sim_foreground=True, in_simulation=True, in_cockpit=True)
    )
    assert ov.apply_visual(vis) is True
    assert ov.visible is True
    assert be.created == [(4, 4)]
    assert be.updates == [(99, (600, 300, 4, 4), 4 * 4 * 4)]
    assert be.shows == [(99, True)]

    assert ov.apply_visual(vis) is True
    assert len(be.updates) == 1

    assert ov.render(visible=True, rgb=ALERT_RGB, opacity=0.8, target_rect=(0, 0, 104, 104)) is True
    assert len(be.updates) == 2
    assert be.updates[-1] == (99, (50, 50, 4, 4), 64)
    assert len(be.shows) == 1

    # pump_messages(): no-op when backend lacks method; calls backend method when present
    ov.pump_messages()
    pumped: list[bool] = []
    monkeypatch.setattr(be, "pump_messages", lambda: pumped.append(True), raising=False)
    ov.pump_messages()
    assert pumped == [True]


def test_helmet_overlay_hide_errors_and_close(tmp_path: Path) -> None:
    tiny_png = tmp_path / "mask.png"
    tiny_png.write_bytes(_build_png(4, 4, 0, b"".join(b"\x00\x00\xff\xff\x00" for _ in range(4))))

    be = _FakeLayeredBackend(hwnd_to_return=99, rect=(0, 0, 100, 100))
    ov = HelmetOverlay(mask_path=tiny_png, backend=be)
    assert ov.render(visible=True, rgb=VOICE_RGB, opacity=0.4) is True

    hidden_vis = compute_halo_visual(HelmetUiInputs())
    assert ov.apply_visual(hidden_vis) is False
    assert ov.visible is False
    assert be.shows[-1] == (99, False)
    ov.hide()
    assert len(be.shows) == 2

    be.rect = None
    assert ov.render(visible=True, rgb=WARN_RGB, opacity=0.5) is False

    be.rect = (0, 0, 100, 100)
    be.update_ok = False
    assert ov.render(visible=True, rgb=WARN_RGB, opacity=0.5) is False

    be.update_ok = True
    assert ov.render(visible=True, rgb=VOICE_RGB, opacity=0.4) is True
    ov.set_enabled(False)
    assert not bool(ov.enabled)
    assert not bool(ov.visible)
    assert be.destroyed == [99]
    assert ov.render(visible=True, rgb=VOICE_RGB, opacity=0.4) is False
    ov.set_enabled(True)
    assert bool(ov.enabled)

    be_fail = _FakeLayeredBackend(hwnd_to_return=0, rect=(0, 0, 100, 100))
    ov_fail = HelmetOverlay(mask_path=tiny_png, backend=be_fail)
    assert ov_fail.render(visible=True, rgb=NEUTRAL_RGB, opacity=0.2) is False
    ov_fail.close()
    assert be_fail.destroyed == []
