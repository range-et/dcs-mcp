# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit and integration tests for cockpit_geometry.py and head_aim_cursor.py (100% branch cov)."""

from __future__ import annotations

import ctypes
import json
import math
import socket
import struct
import sys
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import cockpit_geometry as cg
from dcsctl.adapters import head_aim_cursor as hac
from dcsctl.adapters.cockpit_geometry import (
    CockpitGeometryMap,
    CockpitSwitchEntry,
    detect_active_seat,
    load_cockpit_geometry,
    parse_clickable_connectors,
    parse_edm_connectors,
    parse_views_metadata,
)
from dcsctl.adapters.head_aim_cursor import (
    DEFAULT_CAMERA_UDP_PORT,
    CameraUdpListener,
    CursorPlatform,
    HeadAimConfig,
    HeadAimCursorController,
    HotasBindings,
    HotasButtonSpec,
    HotasState,
    HotasZoomAxisSpec,
    make_win32_platform,
    normalize_virtual_desktop_coords,
    parse_camera_packet,
    poll_winmm_hotas,
    win32_get_cursor_pos,
    win32_get_dcs_client_rect,
    win32_is_cursor_visible,
    win32_send_mouse_button,
    win32_send_mouse_move,
    win32_send_mouse_wheel,
)
from dcsctl.core.errors import IoError, UnsupportedPlatformError
from dcsctl.core.gaze import CameraPose

# ---------------------------------------------------------------------------
# Helpers for synthetic EDM v10 binary generation
# ---------------------------------------------------------------------------


def _pack_inline_str(text: str) -> bytes:
    raw = text.encode("latin1")
    return struct.pack("<I", len(raw)) + raw


def _pack_ident_mat(tx: float = 0.0, ty: float = 0.0, tz: float = 0.0) -> bytes:
    return struct.pack(
        "<16d",
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        tx,
        ty,
        tz,
        1.0,
    )


def _pack_anim_payload(
    tx: float,
    ty: float,
    tz: float,
    *,
    with_tracks: bool = False,
    bone_inv: bool = False,
) -> bytes:
    base = _pack_ident_mat(0.0, 0.0, 0.0)
    pos3 = struct.pack("<3d", tx, ty, tz)
    q_ident = struct.pack("<4d", 0.0, 0.0, 0.0, 1.0)
    scale = struct.pack("<3d", 1.0, 1.0, 1.0)
    if with_tracks:
        p_tracks = struct.pack("<III4d", 1, 10, 1, 0.0, 0.0, 0.0, 0.0)
        r_tracks = struct.pack("<III5d", 1, 11, 1, 0.0, 0.0, 0.0, 0.0, 1.0)
        s_tracks = struct.pack(
            "<III5dI4d", 1, 12, 1, 0.0, 0.0, 0.0, 0.0, 1.0, 1, 0.0, 1.0, 1.0, 1.0
        )
    else:
        p_tracks = struct.pack("<I", 0)
        r_tracks = struct.pack("<I", 0)
        s_tracks = struct.pack("<I", 0)
    extra = _pack_ident_mat() if bone_inv else b""
    return base + pos3 + q_ident + q_ident + scale + p_tracks + r_tracks + s_tracks + extra


def _build_synthetic_edm(
    *,
    nodes: list[tuple[str, str, bytes, bytes]],
    parents: list[int],
    connectors: list[tuple[str, int, bytes]],
    extra_strings: list[str] | None = None,
    section_name: str = "CONNECTORS",
    section_count: int = 1,
    override_node_count: int | None = None,
    override_conn_count: int | None = None,
) -> bytes:
    strings = [
        "model::RootNode",
        "model::Node",
        "model::TransformNode",
        "model::Bone",
        "model::ArgVisibilityNode",
        "model::ArgRotationNode",
        "model::ArgPositionNode",
        "model::ArgAnimationNode",
        "model::ArgScaleNode",
        "model::ArgAnimatedBone",
        "CONNECTORS",
        "LIGHT_NODES",
        "model::Connector",
        "model::Property<unsigned int>",
        "model::Property<int>",
        "model::Property<float>",
        "model::Property<bool>",
        "model::Property<osg::Vec2f>",
        "model::Property<osg::Vec3f>",
        "model::Property<osg::Vec4f>",
        "model::Property<std::string>",
        "PROP_KEY",
    ]
    if extra_strings:
        strings.extend(extra_strings)
    idx_of = {s: i for i, s in enumerate(strings)}
    lut = b"\x00".join(s.encode("latin1") for s in strings) + b"\x00"
    buf = bytearray()
    buf += b"EDM"
    buf += struct.pack("<HI", 10, len(lut))
    buf += lut
    buf += struct.pack("<II", 0, 0)  # indexA, indexB
    node_cnt = len(nodes) if override_node_count is None else override_node_count
    buf += struct.pack("<I", node_cnt)
    for ntype, nname, props_bytes, body_bytes in nodes:
        buf += struct.pack("<I", idx_of[ntype])
        buf += _pack_inline_str(nname)
        buf += struct.pack("<I", 0)
        buf += props_bytes
        buf += body_bytes
    buf += struct.pack(f"<{len(parents)}I", *parents)
    buf += struct.pack("<I", section_count)
    if section_count > 0:
        buf += struct.pack("<I", idx_of[section_name])
        conn_cnt = len(connectors) if override_conn_count is None else override_conn_count
        buf += struct.pack("<I", conn_cnt)
        for cname, pidx, props_bytes in connectors:
            buf += struct.pack("<I", idx_of["model::Connector"])
            buf += _pack_inline_str(cname)
            buf += struct.pack("<I", 0)
            buf += props_bytes
            buf += struct.pack("<II", pidx, 0)
    return bytes(buf)


def _pack_all_props(strings_idx: dict[str, int]) -> bytes:
    out = bytearray(struct.pack("<I", 8))
    pk = strings_idx["PROP_KEY"]
    out += struct.pack("<III", strings_idx["model::Property<unsigned int>"], pk, 7)
    out += struct.pack("<IIi", strings_idx["model::Property<int>"], pk, -3)
    out += struct.pack("<IIf", strings_idx["model::Property<float>"], pk, 1.5)
    out += struct.pack("<IIB", strings_idx["model::Property<bool>"], pk, 1)
    out += struct.pack("<II2f", strings_idx["model::Property<osg::Vec2f>"], pk, 1.0, 2.0)
    out += struct.pack("<II3f", strings_idx["model::Property<osg::Vec3f>"], pk, 1.0, 2.0, 3.0)
    out += struct.pack("<II4f", strings_idx["model::Property<osg::Vec4f>"], pk, 1.0, 2.0, 3.0, 4.0)
    out += struct.pack("<II", strings_idx["model::Property<std::string>"], pk)
    out += _pack_inline_str("hello")
    return bytes(out)


# ---------------------------------------------------------------------------
# Tests: cockpit_geometry.py — EDM v10 binary parser
# ---------------------------------------------------------------------------


def test_parse_edm_connectors_full_node_graph_and_transforms(tmp_path: Path) -> None:
    s_idx = {
        "model::Property<unsigned int>": 13,
        "model::Property<int>": 14,
        "model::Property<float>": 15,
        "model::Property<bool>": 16,
        "model::Property<osg::Vec2f>": 17,
        "model::Property<osg::Vec3f>": 18,
        "model::Property<osg::Vec4f>": 19,
        "model::Property<std::string>": 20,
        "PROP_KEY": 21,
    }
    no_props = struct.pack("<I", 0)
    vis_body = struct.pack("<III2d", 1, 575, 1, -1.0, 0.5)
    nan_mat = _pack_ident_mat(float("nan"), 0.0, 0.0)
    nodes = [
        ("model::Node", "", no_props, b""),  # 0: root
        ("model::TransformNode", "panel", _pack_all_props(s_idx), _pack_ident_mat(0.5, -0.2, 0.1)),
        ("model::TransformNode", "pnt_1", no_props, _pack_ident_mat(0.1, -0.1, -0.3)),  # 2 -> 1
        ("model::Bone", "bone1", no_props, _pack_ident_mat(0.2, 0.0, 0.0) + _pack_ident_mat()),
        ("model::ArgVisibilityNode", "vis1", no_props, vis_body),  # 4 -> 1
        (
            "model::ArgRotationNode",
            "rot1",
            no_props,
            _pack_anim_payload(0.3, -0.4, 0.2, with_tracks=True),
        ),
        ("model::ArgPositionNode", "pos1", no_props, _pack_anim_payload(0.4, -0.5, -0.2)),
        ("model::ArgAnimationNode", "ani1", no_props, _pack_anim_payload(0.1, 0.2, 0.3)),
        (
            "model::ArgScaleNode",
            "scl1",
            no_props,
            _pack_anim_payload(0.2, -0.1, 0.0, with_tracks=True),
        ),
        (
            "model::ArgAnimatedBone",
            "ab1",
            no_props,
            _pack_anim_payload(0.7, -0.6, 0.4, bone_inv=True),
        ),
        ("model::TransformNode", "nan_node", no_props, nan_mat),  # 10 -> 0
        (
            "model::TransformNode",
            "self_parent",
            no_props,
            _pack_ident_mat(0.2, 0.2, 0.2),
        ),  # 11 -> 11
        ("model::TransformNode", "cyc_a", no_props, _pack_ident_mat(0.1, 0.0, 0.0)),  # 12 -> 13
        ("model::TransformNode", "cyc_b", no_props, _pack_ident_mat(0.2, 0.0, 0.0)),  # 13 -> 12
    ]
    parents = [0xFFFFFFFF, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 11, 13, 12]
    connectors = [
        ("pnt_1", 2, no_props),
        ("pnt_bone", 3, no_props),
        ("pnt_vis", 4, no_props),
        ("pnt_rot", 5, no_props),
        ("pnt_pos", 6, no_props),
        ("pnt_ani", 7, no_props),
        ("pnt_scl", 8, no_props),
        ("pnt_ab", 9, no_props),
        ("pnt_nan", 10, no_props),
        ("pnt_self", 11, no_props),
        ("pnt_cyc", 12, no_props),
        ("", 2, no_props),
        ("pnt_oob", 999, no_props),
    ]
    edm_file = tmp_path / "cockpit.edm"
    edm_file.write_bytes(_build_synthetic_edm(nodes=nodes, parents=parents, connectors=connectors))
    out = parse_edm_connectors(edm_file)
    assert out["pnt_1"] == pytest.approx((0.6, -0.3, -0.2))
    assert out["pnt_bone"] == pytest.approx((0.7, -0.2, 0.1))
    assert out["pnt_vis"] == pytest.approx((0.5, -0.2, 0.1))
    assert out["pnt_rot"] == pytest.approx((0.3, -0.4, 0.2))
    assert out["pnt_pos"] == pytest.approx((0.4, -0.5, -0.2))
    assert out["pnt_ani"] == pytest.approx((0.1, 0.2, 0.3))
    assert out["pnt_scl"] == pytest.approx((0.2, -0.1, 0.0))
    assert out["pnt_ab"] == pytest.approx((0.7, -0.6, 0.4))
    assert out["pnt_self"] == pytest.approx((0.2, 0.2, 0.2))
    assert out["pnt_cyc"] == pytest.approx((0.3, 0.0, 0.0))
    assert "pnt_nan" not in out
    assert "pnt_oob" not in out
    assert "" not in out


def test_parse_edm_connectors_large_file_fallback_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_props = struct.pack("<I", 0)
    valid = _build_synthetic_edm(
        nodes=[
            ("model::Node", "", no_props, b""),
            ("model::TransformNode", "s", no_props, _pack_ident_mat(0.5, -0.3, 0.1)),
        ],
        parents=[0xFFFFFFFF, 0],
        connectors=[("pnt_49", 1, no_props)],
    )
    edm_file = tmp_path / "small.edm"
    edm_file.write_bytes(valid)
    # Trigger prefix-too-small fallback to full read
    monkeypatch.setattr(cg, "_EDM_INITIAL_READ_BYTES", 32)
    assert parse_edm_connectors(edm_file)["pnt_49"] == pytest.approx((0.5, -0.3, 0.1))
    # Fallback full read raising OSError
    bad_full = tmp_path / "bad_full.edm"
    bad_full.write_bytes(b"EDM" + struct.pack("<HI", 10, 4) + b"bad\x00" + b"\x00" * 100)
    assert parse_edm_connectors(bad_full) == {}
    orig_read_bytes = Path.read_bytes

    def _boom_read_bytes(self: Path) -> bytes:
        if self == edm_file:
            raise OSError("disk read failed")
        return orig_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", _boom_read_bytes)
    assert parse_edm_connectors(edm_file) == {}


def test_parse_edm_connectors_malformed_variants(tmp_path: Path) -> None:
    no_props = struct.pack("<I", 0)
    # Missing file
    assert parse_edm_connectors(tmp_path / "missing.edm") == {}
    # Too short / bad magic
    p = tmp_path / "bad.edm"
    p.write_bytes(b"NOPE")
    assert parse_edm_connectors(p) == {}
    # Wrong version (v8)
    p.write_bytes(b"EDM" + struct.pack("<HI", 8, 0))
    assert parse_edm_connectors(p) == {}
    # Truncated LUT
    p.write_bytes(b"EDM" + struct.pack("<HI", 10, 999) + b"abc")
    assert parse_edm_connectors(p) == {}
    # Missing model::Node in LUT
    p.write_bytes(b"EDM" + struct.pack("<HI", 10, 5) + b"NONE\x00" + b"\x00" * 16)
    assert parse_edm_connectors(p) == {}
    # Root pattern not found
    p.write_bytes(b"EDM" + struct.pack("<HI", 10, 12) + b"model::Node\x00" + b"\x01" * 16)
    assert parse_edm_connectors(p) == {}
    # Zero node count
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[("model::Node", "", no_props, b"")],
            parents=[0xFFFFFFFF],
            connectors=[],
            override_node_count=0,
        )
    )
    assert parse_edm_connectors(p) == {}
    # Excessive node count
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[("model::Node", "", no_props, b"")],
            parents=[0xFFFFFFFF],
            connectors=[],
            override_node_count=cg._EDM_MAX_NODES + 1,
        )
    )
    assert parse_edm_connectors(p) == {}
    # Excessive connector count
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[("model::Node", "", no_props, b"")],
            parents=[0xFFFFFFFF],
            connectors=[],
            override_conn_count=cg._EDM_MAX_CONNECTORS + 1,
        )
    )
    assert parse_edm_connectors(p) == {}
    # Non-CONNECTORS first section and zero sections return empty dict cleanly
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[("model::Node", "", no_props, b"")],
            parents=[0xFFFFFFFF],
            connectors=[],
            section_name="LIGHT_NODES",
        )
    )
    assert parse_edm_connectors(p) == {}
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[("model::Node", "", no_props, b"")],
            parents=[0xFFFFFFFF],
            connectors=[],
            section_count=0,
        )
    )
    assert parse_edm_connectors(p) == {}
    # Unsupported node type
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[
                ("model::Node", "", no_props, b""),
                ("model::MysteryNode", "m", no_props, b""),
            ],
            parents=[0xFFFFFFFF, 0],
            connectors=[],
            extra_strings=["model::MysteryNode"],
        )
    )
    assert parse_edm_connectors(p) == {}
    # Unsupported property type
    bad_prop = struct.pack("<III", 1, 22, 21)
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[
                ("model::Node", "", no_props, b""),
                ("model::TransformNode", "m", bad_prop, _pack_ident_mat()),
            ],
            parents=[0xFFFFFFFF, 0],
            connectors=[],
            extra_strings=["model::Property<mystery>"],
        )
    )
    assert parse_edm_connectors(p) == {}
    # Out-of-range LUT string index
    oob_prop = struct.pack("<III", 1, 9999, 0)
    p.write_bytes(
        _build_synthetic_edm(
            nodes=[
                ("model::Node", "", no_props, b""),
                ("model::TransformNode", "m", oob_prop, _pack_ident_mat()),
            ],
            parents=[0xFFFFFFFF, 0],
            connectors=[],
        )
    )
    assert parse_edm_connectors(p) == {}
    # Truncated connector list
    raw_valid = _build_synthetic_edm(
        nodes=[("model::Node", "", no_props, b"")],
        parents=[0xFFFFFFFF],
        connectors=[("pnt_1", 0, no_props)],
    )
    p.write_bytes(raw_valid[:-6])
    assert parse_edm_connectors(p) == {}


# ---------------------------------------------------------------------------
# Tests: cockpit_geometry.py — Lua parsers (clickabledata, devices, commands, Views)
# ---------------------------------------------------------------------------


def test_parse_clickable_connectors_all_forms_and_lua_edge_cases(tmp_path: Path) -> None:
    devices_lua = tmp_path / "devices.lua"
    devices_lua.write_text(
        """
        --[[ block comment ]]
        local count = 2
        devices = {}
        devices["FIXED"] = 1 -- explicit
        devices["NO_NUM"] = something_weird
        devices["SMS"] = counter()
        devices['UFC'] = counter()
        """,
        encoding="utf-8",
    )
    cmd_defs = tmp_path / "command_defs.lua"
    cmd_defs.write_text(
        """
        start_command = 3000
        count = start_command
        for i = 1, 2 do
            mdi_cmds["PB_" .. i] = counter()
            other_cmds["X_" .. j] = 1
        end
        for bad = 1, 2 do
            -- no matching assign
        end
        count = 3050
        count = start_command + 10
        top_cmds["DIRECT"] = counter()
        inline_empty = {}
        deferred_not_table =
        unrelated_call()
        sms_commands =
        {
            MasterArm = counter(),
            Reset = counter2(),
            Aux = counter3(),
            Offset = start_command + 7,
            Fixed = 3999,
        }
        one_line_tbl = { A = 3500,
            B = 3501 }
        """,
        encoding="utf-8",
    )
    clickable_lua = tmp_path / "clickabledata.lua"
    clickable_lua.write_text(
        r"""
        elements = {}
        -- comment with "quotes" and \'escaped\'
        elements["pnt_rot"] = default_axis_limited(
            _("HUD \"Dim\" -- Knob"), devices.SMS, sms_commands.MasterArm, 1
        )
        elements["pnt_rot"] = default_button(_("Duplicate ignored"), devices.SMS, 9999)
        elements["pnt_multi"] = multiposition_switch(
            _('Mode \'A\' -- Sel'), devices["UFC"], sms_commands.Reset, 2, rio_only
        )
        elements["pnt_btn"] = default_button(
            _("Master Caution"), devices.FIXED, sms_commands.Aux, 3, pilot_only
        )
        elements["pnt_sw"] = default_2_position_tumb(_("Master Arm"), 0, 3002, 4)
        elements["pnt_unk"] = weird_widget(_("Weird"), unknown_dev, mdi_cmds.PB_2)
        elements["pnt_unres"] = default_3_position_tumb(no_hint_var, devices.SMS, unknown_ref)
        elements["pnt_empty_args"] = default_button()
        elements["pnt_not_call"] = some_var
        elements["pnt_tbl_rot"] = {
            class = {class_type.LEV},
            hint = _("Lever Knob"),
            device = devices.SMS,
            action = {sms_commands.Offset},
        }
        elements["pnt_tbl_btn"] = {
            class = {class_type.BTN},
            hint = _("Push Btn"),
            device = devices.UFC,
            action = {sms_commands.Fixed},
        }
        elements["pnt_tbl_sw"] = {
            class = {class_type.TUMB, class_type.LEV},
            hint = _("Wing Fold"),
            device = devices.SMS,
            action = {top_cmds.DIRECT},
        }
        elements["pnt_tbl_unk"] = {
            class = {class_type.OTHER},
            action = {},
        }
        elements["pnt_tbl_noclass"] = {
            hint = _("No class"),
        }
        elements["pnt_unbal"] = default_button(_("Unbalanced", devices.SMS, 3123
        """,
        encoding="utf-8",
    )
    parsed = parse_clickable_connectors(clickable_lua)
    assert parsed["pnt_rot"] == (3, 3012, 'HUD \\"Dim\\" -- Knob', "rotary")
    assert parsed["pnt_multi"] == (4, 10101, "Mode \\'A\\' -- Sel", "rotary")
    assert parsed["pnt_btn"] == (1, 3001, "Master Caution", "button")
    assert parsed["pnt_sw"] == (0, 3002, "Master Arm", "switch")
    assert parsed["pnt_unk"] == (0, 3002, "Weird", "unknown")
    assert parsed["pnt_unres"] == (3, 0, "", "switch")
    assert "pnt_empty_args" not in parsed
    assert "pnt_not_call" not in parsed
    assert parsed["pnt_tbl_rot"] == (3, 3007, "Lever Knob", "rotary")
    assert parsed["pnt_tbl_btn"] == (4, 3999, "Push Btn", "button")
    assert parsed["pnt_tbl_sw"] == (3, 3011, "Wing Fold", "switch")
    assert parsed["pnt_tbl_unk"] == (0, 0, "", "unknown")
    assert parsed["pnt_tbl_noclass"] == (0, 0, "No class", "unknown")
    assert "pnt_unbal" not in parsed

    # Trailing EOF right after elements["x"] =
    eof_lua = tmp_path / "eof.lua"
    eof_lua.write_text('elements["pnt_eof"] = ', encoding="utf-8")
    assert parse_clickable_connectors(eof_lua, tmp_path / "no_dev.lua") == {}
    # Missing files return empty cleanly
    assert parse_clickable_connectors(tmp_path / "missing.lua") == {}
    assert cg._parse_devices_lua(tmp_path / "missing_dev.lua") == {}
    assert cg._parse_command_defs_lua(tmp_path / "missing_cmd.lua") == {}
    # Unclosed for loop in command_defs.lua
    unclosed_cmd = tmp_path / "unclosed_cmd.lua"
    unclosed_cmd.write_text('for i = 1, 2 do\n  t["A_"..i] = counter()\n', encoding="utf-8")
    assert cg._parse_command_defs_lua(unclosed_cmd)["t.A_2"] == 3002
    # Empty arg split + quoted/escaped args in _split_top_level_args
    assert cg._split_top_level_args(r'"a\"b", (1, 2), ') == [r'"a\"b"', "(1, 2)"]
    assert cg._split_top_level_args("'a,b', \"c,d\", {1, 2}") == ["'a,b'", '"c,d"', "{1, 2}"]
    assert cg._extract_balanced("(", 0, "(", ")") == ("", 1)
    assert cg._extract_balanced('("a\\"b" \'c\')', 0, "(", ")") == ('"a\\"b" \'c\'', 12)


def test_parse_views_metadata_all_variants(tmp_path: Path) -> None:
    views = tmp_path / "Views.lua"
    views.write_text(
        """
        ViewSettings = {
            Cockpit = {
                [1] = {
                    CockpitLocalPoint = { 7.115, 1.398, 0.0 },
                    CameraViewAngleLimits = { 30.0, 140.0 },
                },
                [2] = {
                    CockpitLocalPoint = { 5.596, 1.605, 0.0 },
                    CameraViewAngleLimits = { 25.0, 130.0 },
                },
                [3] = {
                    CockpitLocalPoint = { 1.0 },
                    CameraViewAngleLimits = { 180.0, 20.0 },
                },
            },
        }
        local function head_pos_default(tab)
            tab.viewAngle = tab.viewAngle or 85
            return tab
        end
        SnapViews = {
            [1] = {
                [13] = head_pos_default({}),
            },
            [2] = {
                [13] = { viewAngle = 72.5 },
            },
            [3] = {
                [1] = { viewAngle = 50.0 },
            },
        }
        """,
        encoding="utf-8",
    )
    meta = parse_views_metadata(views)
    assert meta["pilot"] == ((7.115, 1.398, 0.0), 85.0, (30.0, 140.0))
    assert meta["rio"] == ((5.596, 1.605, 0.0), 72.5, (25.0, 130.0))
    assert meta["seat_3"] == ((0.0, 0.0, 0.0), 85.0, (20.0, 140.0))

    # Missing file, missing ViewSettings, missing Cockpit, missing SnapViews
    assert parse_views_metadata(tmp_path / "no.lua") == {}
    empty_vs = tmp_path / "empty_vs.lua"
    empty_vs.write_text("Other = {}", encoding="utf-8")
    assert parse_views_metadata(empty_vs) == {}
    no_cpt = tmp_path / "no_cpt.lua"
    no_cpt.write_text("ViewSettings = { Chase = {} }", encoding="utf-8")
    assert parse_views_metadata(no_cpt) == {}
    no_sv = tmp_path / "no_sv.lua"
    no_sv.write_text(
        """
        ViewSettings = { Cockpit = { [1] = {} } }
        local function head_pos_default(t)
            tab.viewAngle = tab.viewAngle or 63
        end
        """,
        encoding="utf-8",
    )
    assert parse_views_metadata(no_sv)["pilot"] == ((0.0, 0.0, 0.0), 63.0, (20.0, 140.0))
    no_sv2 = tmp_path / "no_sv2.lua"
    no_sv2.write_text("ViewSettings = { Cockpit = { [1] = {} } }", encoding="utf-8")
    assert parse_views_metadata(no_sv2)["pilot"][1] == 75.0
    # Compact Views.lua with zero trailing whitespace so while idx < len(...) exits cleanly
    compact = tmp_path / "compact.lua"
    compact.write_text(
        "ViewSettings={Cockpit={[1]={}}} SnapViews={[1]={[13]={viewAngle=70}}}",
        encoding="utf-8",
    )
    assert parse_views_metadata(compact)["pilot"][1] == 70.0


# ---------------------------------------------------------------------------
# Tests: cockpit_geometry.py — load_cockpit_geometry, FOV overrides, caching, seats
# ---------------------------------------------------------------------------


def _make_fake_dcs_mod(
    root: Path,
    mod_name: str,
    edm_rel: str,
    clickable_rel: str,
    *,
    views_rel: str | None = "Views.lua",
    devices_rel: str | None = "Cockpit/Scripts/devices.lua",
    two_seat: bool = False,
) -> Path:
    mod_dir = root / "Mods" / "aircraft" / mod_name
    edm_path = mod_dir / edm_rel
    edm_path.parent.mkdir(parents=True, exist_ok=True)
    no_props = struct.pack("<I", 0)
    edm_bytes = _build_synthetic_edm(
        nodes=[
            ("model::Node", "", no_props, b""),
            ("model::TransformNode", "pnt_1", no_props, _pack_ident_mat(0.7, -0.2, -0.3)),
            ("model::TransformNode", "pnt_2", no_props, _pack_ident_mat(-1.2, -0.5, 0.0)),
        ],
        parents=[0xFFFFFFFF, 0, 0],
        connectors=[("pnt_1", 1, no_props), ("pnt_2", 2, no_props)],
    )
    edm_path.write_bytes(edm_bytes)
    click_path = mod_dir / clickable_rel
    click_path.parent.mkdir(parents=True, exist_ok=True)
    click_path.write_text(
        """
        elements["pnt_1"] = default_2_position_tumb(
            _("Master Arm"), devices.SMS, 3001, 1, pilot_only
        )
        elements["pnt_2"] = default_button(_("RIO Hook"), devices.SMS, 3002, 2, rio_only)
        elements["pnt_missing_edm"] = default_button(_("Missing"), devices.SMS, 3003, 3)
        """,
        encoding="utf-8",
    )
    if devices_rel is not None:
        dev_path = mod_dir / devices_rel
        dev_path.parent.mkdir(parents=True, exist_ok=True)
        dev_path.write_text('devices["SMS"] = 23\n', encoding="utf-8")
    if views_rel is not None:
        v_path = mod_dir / views_rel
        v_path.parent.mkdir(parents=True, exist_ok=True)
        rio_block = (
            "[2] = { CockpitLocalPoint = { 5.5, 1.6, 0.0 }, CameraViewAngleLimits = { 30, 140 } },"
            if two_seat
            else ""
        )
        v_path.write_text(
            f"""
            ViewSettings = {{
                Cockpit = {{
                    [1] = {{
                        CockpitLocalPoint = {{ 7.0, 1.4, 0.0 }},
                        CameraViewAngleLimits = {{ 20, 140 }},
                    }},
                    {rio_block}
                }},
            }}
            SnapViews = {{ [1] = {{ [13] = {{ viewAngle = 63 }} }} }}
            """,
            encoding="utf-8",
        )
    return mod_dir


def test_load_cockpit_geometry_resolution_fov_cache_and_seats(tmp_path: Path) -> None:
    dcs = tmp_path / "DCS"
    cache = tmp_path / "cache"
    # Missing Mods/aircraft
    assert load_cockpit_geometry(dcs, "FA-18C_hornet", cache_dir=cache) is None

    # Create F14 two-seat, P-51D + TF-51D views fallback, generic custom mod, and non-clickable FC3
    _make_fake_dcs_mod(
        dcs,
        "F14",
        "Shapes/F14B_Cockpit.edm",
        "Cockpit/clickabledata.lua",
        views_rel="Entry/Views.lua",
        devices_rel="Cockpit/devices.lua",
        two_seat=True,
    )
    _make_fake_dcs_mod(
        dcs,
        "P-51D",
        "Cockpit/Shape/Cockpit_P-51D-25-NA.edm",
        "Cockpit/Scripts/clickabledata.lua",
        views_rel=None,
    )
    _make_fake_dcs_mod(
        dcs,
        "TF-51D",
        "Cockpit/Shape/Cockpit_TF-51D.edm",
        "Cockpit/Scripts/clickabledata.lua",
        views_rel="Views.lua",
    )
    _make_fake_dcs_mod(
        dcs,
        "CustomJet",
        "Cockpit/Custom_Cockpit.edm",
        "Cockpit/clickabledata.lua",
        views_rel=None,
        devices_rel=None,
    )
    (dcs / "Mods" / "aircraft" / "CustomJet" / "Cockpit" / "Shape").mkdir(parents=True)
    (dcs / "Mods" / "aircraft" / "readme.txt").write_text("hi", encoding="utf-8")
    (dcs / "Mods" / "aircraft" / "F-15C").mkdir(parents=True)

    # F-14B pilot vs rio seat shift & access filtering
    pilot_geom = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, seat="pilot")
    assert pilot_geom is not None
    assert [s.connector for s in pilot_geom.switches] == ["pnt_1"]
    assert pilot_geom.switches[0].cx == pytest.approx(0.7)
    assert pilot_geom.default_fov_deg == 63.0

    # Cache hit returns identical object
    pilot_cached = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, seat="pilot")
    assert pilot_cached == pilot_geom

    # RIO seat shifts switches by (7.0-5.5, 1.4-1.6, 0.0) = (+1.5, -0.2, 0.0)
    rio_geom = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, seat="rio")
    assert rio_geom is not None
    assert [s.connector for s in rio_geom.switches] == ["pnt_2"]
    assert (rio_geom.switches[0].cx, rio_geom.switches[0].cy) == pytest.approx((0.3, -0.7))

    # P-51D inherits TF-51D Views.lua fallback
    p51_geom = load_cockpit_geometry(dcs, "P-51D", cache_dir=cache)
    assert p51_geom is not None
    assert p51_geom.cockpit_eye_xyz == (7.0, 1.4, 0.0)

    # Generic fallback scan for unknown aircraft prefix + no Views.lua
    custom_geom = load_cockpit_geometry(dcs, "CustomJet_Block2", cache_dir=cache)
    assert custom_geom is not None
    assert custom_geom.cockpit_eye_xyz == (0.0, 0.0, 0.0)
    assert custom_geom.default_fov_deg == 75.0

    # Non-clickable FC3, known-but-uninstalled FA-18C, & unknown aircraft return None
    assert load_cockpit_geometry(dcs, "F-15C", cache_dir=cache) is None
    assert load_cockpit_geometry(dcs, "FA-18C_hornet", cache_dir=cache) is None
    assert load_cockpit_geometry(dcs, "UnknownPlane", cache_dir=cache) is None

    # detect_active_seat
    assert detect_active_seat((0.0, 0.0, 0.0), {}) == "pilot"
    seat_eyes = {"pilot": (7.115, 1.398, 0.0), "rio": (5.596, 1.605, 0.0)}
    assert detect_active_seat((7.1, 1.4, 0.0), seat_eyes) == "pilot"
    assert detect_active_seat((5.6, 1.6, 0.0), seat_eyes) == "rio"


def test_load_cockpit_geometry_user_fov_and_cache_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs = tmp_path / "DCS"
    cache = tmp_path / "cache"
    sg = tmp_path / "SavedGames"
    _make_fake_dcs_mod(
        dcs,
        "F14",
        "Shapes/F14B_Cockpit.edm",
        "Cockpit/clickabledata.lua",
        views_rel="Entry/Views.lua",
        devices_rel="Cockpit/devices.lua",
        two_seat=True,
    )
    pilot_geom = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, seat="pilot")
    assert pilot_geom is not None

    # User FOV overrides: options.lua without defaultFOV, valid, out-of-range, then SnapViews.lua
    (sg / "Config" / "View").mkdir(parents=True)
    options = sg / "Config" / "options.lua"
    options.write_text('options = { ["graphics"] = {} }', encoding="utf-8")
    assert cg._read_options_default_fov(options) is None
    options.write_text('options = { ["graphics"] = { ["defaultFOV"] = 78 } }', encoding="utf-8")
    g_opt = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, saved_games_dir=sg)
    assert g_opt is not None
    assert g_opt.default_fov_deg == 78.0

    # Out-of-range options FOV ignored
    options.write_text('options = { ["defaultFOV"] = 250 }', encoding="utf-8")
    g_opt_bad = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, saved_games_dir=sg)
    assert g_opt_bad is not None
    assert g_opt_bad.default_fov_deg == 63.0

    # SnapViews.lua overrides options.lua (pilot and _RIO key)
    snapviews = sg / "Config" / "View" / "SnapViews.lua"
    snapviews.write_text(
        """
        SnapViews = {
            ["F-14B"] = { [13] = { ["viewAngle"] = 82.5 } },
            ["F-14B_RIO"] = { [13] = { viewAngle = 91.0 } },
            ["BAD_FOV"] = { [13] = { viewAngle = 0.0 } },
            ["NO_13"] = { [1] = { viewAngle = 55.0 } },
            ["NO_VA"] = { [13] = { hAngle = 0.0 } },
        }
        """,
        encoding="utf-8",
    )
    g_sv = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, saved_games_dir=sg)
    assert g_sv is not None
    assert g_sv.default_fov_deg == 82.5
    g_sv_rio = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, seat="rio", saved_games_dir=sg)
    assert g_sv_rio is not None
    assert g_sv_rio.default_fov_deg == 91.0
    assert cg._read_user_snapview_fov(snapviews, "BAD_FOV", "pilot") is None
    assert cg._read_user_snapview_fov(snapviews, "NO_13", "pilot") is None
    assert cg._read_user_snapview_fov(snapviews, "NO_VA", "pilot") is None
    assert cg._read_user_snapview_fov(snapviews, "MISSING_AC", "pilot") is None
    assert cg._read_user_snapview_fov(sg / "nope.lua", "F-14B", "pilot") is None
    assert cg._read_options_default_fov(sg / "nope.lua") is None

    orig_read_text = Path.read_text

    def _boom_read(self: Path, *args: Any, **kwargs: Any) -> str:
        if self in (snapviews, options):
            raise OSError("locked")
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _boom_read)
    assert cg._read_user_snapview_fov(snapviews, "F-14B", "pilot") is None
    assert cg._read_options_default_fov(options) is None


def test_load_cockpit_geometry_cache_corruption_and_write_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs = tmp_path / "DCS"
    cache = tmp_path / "cache"
    _make_fake_dcs_mod(
        dcs,
        "F14",
        "Shapes/F14B_Cockpit.edm",
        "Cockpit/clickabledata.lua",
        views_rel="Entry/Views.lua",
        devices_rel="Cockpit/devices.lua",
        two_seat=True,
    )
    pilot_geom = load_cockpit_geometry(dcs, "F-14B", cache_dir=cache, seat="pilot")
    assert pilot_geom is not None

    cache_path = cg._cache_file_path(cache, "F-14B", "pilot")
    cache_path.write_text("{not json", encoding="utf-8")
    assert cg._load_cached_geometry(cache_path, 1, 1, None) is None
    bad_cache = {"edm_mtime": 1, "clickable_mtime": 1, "fov_override": None, "geometry": "bad"}
    cache_path.write_text(json.dumps(bad_cache), encoding="utf-8")
    assert cg._load_cached_geometry(cache_path, 1, 1, None) is None

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    assert "cockpit_geom" in str(cg._cache_file_path(None, "F-14B", "pilot"))

    def _boom_write(self: Path, *args: Any, **kwargs: Any) -> int:
        raise OSError("read-only")

    monkeypatch.setattr(Path, "write_text", _boom_write)
    cg._save_cached_geometry(cache_path, 1, 1, None, pilot_geom)


# ---------------------------------------------------------------------------
# Tests: head_aim_cursor.py — Packet parsing & UDP listener
# ---------------------------------------------------------------------------


def _sample_json_packet(**overrides: Any) -> bytes:
    base: dict[str, Any] = {
        "px": 3.533,
        "py": 1.156,
        "pz": 0.0,
        "xx": 1.0,
        "xy": 0.0,
        "xz": 0.0,
        "yx": 0.0,
        "yy": 1.0,
        "yz": 0.0,
        "zx": 0.0,
        "zy": 0.0,
        "zz": 1.0,
        "sx": 0.0,
        "sy": 0.0,
        "sz": 0.0,
        "hdg": 0.0,
        "pitch": 0.0,
        "bank": 0.0,
        "phase": "simulation",
        "menu": False,
        "fov": None,
        "t": 12.345,
    }
    base.update(overrides)
    return json.dumps(base).encode("utf-8")


def test_parse_camera_packet_json_pipe_and_invalid() -> None:
    pose = parse_camera_packet(_sample_json_packet(sx=None))
    assert pose is not None
    assert pose.px == pytest.approx(3.533)
    assert pose.self_x == 0.0
    assert pose.fov_deg is None
    assert pose.menu_open is False
    assert pose.timestamp_s == pytest.approx(12.345)

    # Long keys + valid fov + numeric menu + string input
    long_pkt = json.dumps(
        {
            "px": 1,
            "py": 2,
            "pz": 3,
            "xx": 1,
            "xy": 0,
            "xz": 0,
            "yx": 0,
            "yy": 1,
            "yz": 0,
            "zx": 0,
            "zy": 0,
            "zz": 1,
            "self_x": 0.5,
            "self_y": 0.5,
            "self_z": 0.5,
            "heading_rad": 0.2,
            "pitch_rad": 0.1,
            "bank_rad": -0.1,
            "timestamp_s": 5.0,
            "phase": "",
            "menu_open": 1,
            "fov_deg": 68.5,
        }
    )
    p_long = parse_camera_packet(long_pkt)
    assert p_long is not None
    assert p_long.self_x == 0.5
    assert p_long.menu_open is True
    assert p_long.fov_deg == 68.5
    assert p_long.phase == "simulation"

    # Pipe key=value format
    pipe = (
        "px=1|py=2|pz=3|xx=1|xy=0|xz=0|yx=0|yy=1|yz=0|zx=0|zy=0|zz=1"
        "|sx=0|sy=0|sz=0|hdg=0|pitch=0|bank=0|phase=simulation|menu=yes|fov=78.0|t=1.5"
    )
    p_pipe = parse_camera_packet(pipe)
    assert p_pipe is not None
    assert p_pipe.menu_open is True
    assert p_pipe.fov_deg == 78.0

    # Pipe with fov=null & out-of-range fov -> fov_deg=None
    pipe_null_fov = pipe.replace("fov=78.0", "fov=null").replace("menu=yes", "menu=no")
    p_nf = parse_camera_packet(pipe_null_fov)
    assert p_nf is not None
    assert p_nf.fov_deg is None
    assert p_nf.menu_open is False
    p_oob_fov = parse_camera_packet(_sample_json_packet(fov=220.0, menu=["nonbool"]))
    assert p_oob_fov is not None
    assert p_oob_fov.fov_deg is None
    assert p_oob_fov.menu_open is False

    # Rejected / malformed packets
    assert parse_camera_packet(b"") is None
    assert parse_camera_packet("x" * 5000) is None
    assert parse_camera_packet(b"\xff\xfe") is None
    assert parse_camera_packet("   ") is None
    assert parse_camera_packet("{bad json") is None
    assert parse_camera_packet("[1, 2, 3]") is None
    assert parse_camera_packet("not_pipe_format") is None
    assert parse_camera_packet("px=1|no_equals") is None
    assert parse_camera_packet("=1|py=2") is None
    assert parse_camera_packet(_sample_json_packet(px=True)) is None
    assert parse_camera_packet(_sample_json_packet(px="abc")) is None
    assert parse_camera_packet(_sample_json_packet(px=float("nan"))) is None
    assert parse_camera_packet(_sample_json_packet(sx="bad")) is None
    assert parse_camera_packet(_sample_json_packet(fov="bad")) is None


def test_camera_udp_listener_loopback_and_validation() -> None:
    assert DEFAULT_CAMERA_UDP_PORT == 17960
    with pytest.raises(ValueError, match="loopback"):
        CameraUdpListener(17960, host="192.168.1.5")
    with pytest.raises(ValueError, match="port"):
        CameraUdpListener(70000)

    # Poll/close before start
    unstarted = CameraUdpListener(0)
    assert unstarted.poll_latest() is None
    unstarted.close()

    with CameraUdpListener(0) as listener:
        port = listener.start()  # idempotent
        assert port > 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"malformed", ("127.0.0.1", port))
            sender.sendto(_sample_json_packet(px=1.0, t=1.0), ("127.0.0.1", port))
            sender.sendto(_sample_json_packet(px=2.5, t=2.0), ("127.0.0.1", port))
        # Poll until datagrams arrive on loopback
        got: CameraPose | None = None
        for _ in range(50):
            got = listener.poll_latest()
            if got is not None and got.px == pytest.approx(2.5):
                break
        assert got is not None
        assert got.px == pytest.approx(2.5)
        assert listener.packets_received >= 1
        assert listener.packets_dropped >= 1
        assert listener.latest_pose == got

    # IPv6 + bind failure + close OSError paths with fake socket
    class _FailSock:
        def __init__(self, fail_bind: bool = True) -> None:
            self.fail_bind = fail_bind
            self.closed = False

        def setblocking(self, flag: bool) -> None:
            _ = flag

        def bind(self, addr: tuple[str, int]) -> None:
            if self.fail_bind:
                raise OSError("in use")

        def getsockname(self) -> tuple[str, int]:
            return ("::1", 17961)

        def close(self) -> None:
            self.closed = True
            raise OSError("close err")

    fail_listener = CameraUdpListener(
        17961, host="::1", sock_factory=lambda _f, _t: _FailSock(True)
    )
    with pytest.raises(OSError, match="in use"):
        fail_listener.start()

    ok_sock = _FailSock(False)
    v6_listener = CameraUdpListener(17961, host="::1", sock_factory=lambda _f, _t: ok_sock)
    assert v6_listener.start() == 17961
    v6_listener.close()
    assert ok_sock.closed is True


# ---------------------------------------------------------------------------
# Tests: head_aim_cursor.py — HOTAS polling & Win32 platform helpers
# ---------------------------------------------------------------------------


def test_poll_winmm_hotas_buttons_pov_zoom_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    bindings = HotasBindings(
        helmet_aim=HotasButtonSpec(slot=0, button_index=2),
        free_aim=HotasButtonSpec(slot=0, pov_dir="up"),
        left_click=HotasButtonSpec(slot=0, pov_dir="right"),
        right_click=HotasButtonSpec(slot=0, pov_dir="down"),
        wheel_up=HotasButtonSpec(slot=0, pov_dir="left"),
        wheel_down=HotasButtonSpec(slot=1, button_index=0),
        zoom_axis=HotasZoomAxisSpec(slot=0, axis="z", raw_min=0, raw_max=1000, inverted=False),
    )

    def _read_ok(slot: int) -> dict[str, int]:
        if slot == 0:
            return {"buttons": 1 << 2, "pov": 0, "z": 250}
        raise IoError("slot 1 disconnected")

    st = poll_winmm_hotas(bindings, read_slot=_read_ok)
    assert st.helmet_aim is True
    assert st.free_aim is True
    assert st.left_click is False
    assert st.wheel_down is False
    assert st.zoom_norm == pytest.approx(0.25)

    # All 4 POV directions + centered + negative + inverted zoom
    assert hac._pov_matches(-1, "up") is False
    assert hac._pov_matches(65535, "up") is False
    assert hac._pov_matches(35000, "up") is True
    assert hac._pov_matches(9000, "right") is True
    assert hac._pov_matches(18000, "down") is True
    assert hac._pov_matches(27000, "left") is True
    assert hac._eval_button(HotasButtonSpec(slot=0), {0: {"buttons": 255}}) is False
    assert hac._eval_zoom(HotasZoomAxisSpec(slot=0, raw_min=10, raw_max=10), {0: {"z": 10}}) is None
    assert hac._eval_zoom(HotasZoomAxisSpec(slot=0, axis="u"), {0: {"z": 10}}) is None
    inv_spec = HotasZoomAxisSpec(slot=0, axis="z", raw_min=0, raw_max=100, inverted=True)
    assert hac._eval_zoom(inv_spec, {0: {"z": 25}}) == pytest.approx(0.75)

    # Default read_slot=None calls winmm_positions; UnsupportedPlatformError handled
    monkeypatch.setattr(
        hac, "winmm_positions", lambda _s: (_ for _ in ()).throw(UnsupportedPlatformError("no win"))
    )
    st_err = poll_winmm_hotas(HotasBindings(helmet_aim=HotasButtonSpec(slot=0, button_index=0)))
    assert st_err.helmet_aim is False


class _FakeUser32:
    def __init__(
        self,
        *,
        cursor_pos: tuple[int, int] | None = (100, 200),
        cursor_showing: bool = True,
        cursor_info_ok: bool = True,
        hwnd: int = 42,
        rect: tuple[int, int, int, int] = (0, 0, 3440, 1440),
        client_rect_ok: bool = True,
        client_to_screen_ok: bool = True,
        screen_origin: tuple[int, int] = (0, 0),
        virt_bounds: tuple[int, int, int, int] = (0, 0, 3440, 1440),
    ) -> None:
        self.cursor_pos = cursor_pos
        self.cursor_showing = cursor_showing
        self.cursor_info_ok = cursor_info_ok
        self.hwnd = hwnd
        self.rect = rect
        self.client_rect_ok = client_rect_ok
        self.client_to_screen_ok = client_to_screen_ok
        self.screen_origin = screen_origin
        self.virt_bounds = virt_bounds
        self.sent_inputs: list[tuple[int, int, int, int]] = []

    def GetCursorPos(self, pt_ptr: Any) -> int:  # noqa: N802
        if self.cursor_pos is None:
            return 0
        pt = pt_ptr._obj
        pt.x, pt.y = self.cursor_pos
        return 1

    def GetCursorInfo(self, ci_ptr: Any) -> int:  # noqa: N802
        if not self.cursor_info_ok:
            return 0
        ci_ptr._obj.flags = 1 if self.cursor_showing else 0
        return 1

    def GetSystemMetrics(self, idx: int) -> int:  # noqa: N802
        mapping = {
            76: self.virt_bounds[0],
            77: self.virt_bounds[1],
            78: self.virt_bounds[2],
            79: self.virt_bounds[3],
        }
        return mapping[idx]

    def SendInput(self, count: int, inp_ptr: Any, size: int) -> int:  # noqa: N802
        _ = (count, size)
        mi = inp_ptr._obj.union.mi
        self.sent_inputs.append((int(mi.dx), int(mi.dy), int(mi.mouse_data), int(mi.dw_flags)))
        return 1

    def GetForegroundWindow(self) -> int:  # noqa: N802
        return self.hwnd

    def GetClientRect(self, hwnd: int, rect_ptr: Any) -> int:  # noqa: N802
        _ = hwnd
        if not self.client_rect_ok:
            return 0
        r = rect_ptr._obj
        r.left, r.top, r.right, r.bottom = self.rect
        return 1

    def ClientToScreen(self, hwnd: int, pt_ptr: Any) -> int:  # noqa: N802
        _ = hwnd
        if not self.client_to_screen_ok:
            return 0
        pt = pt_ptr._obj
        pt.x, pt.y = self.screen_origin
        return 1


def test_win32_platform_helpers_and_virtual_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    assert normalize_virtual_desktop_coords(1720, 720, 0, 0, 3440, 1440) == (32777, 32790)
    assert normalize_virtual_desktop_coords(-1920, 0, -1920, 0, 5360, 1440) == (0, 0)
    assert normalize_virtual_desktop_coords(99999, -50, 0, 0, 1, 1) == (65535, 0)

    u32 = _FakeUser32(screen_origin=(100, 50))
    assert win32_get_cursor_pos(user32=u32) == (100, 200)
    assert win32_is_cursor_visible(user32=u32) is True
    win32_send_mouse_move(1720, 720, user32=u32)
    win32_send_mouse_button("left", True, user32=u32)
    win32_send_mouse_button("left", False, user32=u32)
    win32_send_mouse_button("right", True, user32=u32)
    win32_send_mouse_button("right", False, user32=u32)
    win32_send_mouse_wheel(120, user32=u32)
    win32_send_mouse_wheel(-120, user32=u32)
    win32_send_mouse_wheel(0, user32=u32)
    assert len(u32.sent_inputs) == 7
    assert u32.sent_inputs[0][3] == (0x0001 | 0x8000 | 0x4000)
    assert u32.sent_inputs[1][3] == 0x0002
    assert u32.sent_inputs[2][3] == 0x0004
    assert u32.sent_inputs[3][3] == 0x0008
    assert u32.sent_inputs[4][3] == 0x0010
    assert u32.sent_inputs[5][2:] == (120, 0x0800)
    assert u32.sent_inputs[6][2:] == ((-120) & 0xFFFFFFFF, 0x0800)

    assert win32_get_dcs_client_rect(user32=u32, is_dcs_foreground=lambda _: True) == (
        100,
        50,
        3440,
        1440,
    )
    assert win32_get_dcs_client_rect(user32=u32, is_dcs_foreground=lambda _: False) is None
    assert (
        win32_get_dcs_client_rect(user32=_FakeUser32(hwnd=0), is_dcs_foreground=lambda _: True)
        is None
    )
    assert (
        win32_get_dcs_client_rect(
            user32=_FakeUser32(client_rect_ok=False), is_dcs_foreground=lambda _: True
        )
        is None
    )
    assert (
        win32_get_dcs_client_rect(
            user32=_FakeUser32(rect=(0, 0, 0, 0)), is_dcs_foreground=lambda _: True
        )
        is None
    )
    assert (
        win32_get_dcs_client_rect(
            user32=_FakeUser32(client_to_screen_ok=False), is_dcs_foreground=lambda _: True
        )
        is None
    )
    assert win32_get_cursor_pos(user32=_FakeUser32(cursor_pos=None)) is None
    assert win32_is_cursor_visible(user32=_FakeUser32(cursor_info_ok=False)) is False
    assert win32_is_cursor_visible(user32=_FakeUser32(cursor_showing=False)) is False

    # make_win32_platform exercises every callback wrapper
    plat = make_win32_platform(
        HotasBindings(),
        user32=u32,
        read_slot=lambda _: {"buttons": 0, "pov": 65535},
        is_dcs_foreground=lambda _: True,
    )
    assert plat.get_cursor_pos() == (100, 200)
    plat.send_mouse_move(10, 20)
    plat.send_mouse_button("left", True)
    plat.send_mouse_wheel(120)
    assert plat.get_dcs_client_rect() == (100, 50, 3440, 1440)
    assert plat.is_cursor_visible() is True
    assert plat.poll_hotas() == HotasState()


def test_win32_load_user32_platform_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    # _load_user32 branches: non-win32, missing WinDLL, fake WinDLL
    monkeypatch.setattr(sys, "platform", "linux")
    assert win32_get_cursor_pos() is None
    assert win32_is_cursor_visible() is False
    win32_send_mouse_move(1, 2)
    win32_send_mouse_button("left", True)
    win32_send_mouse_wheel(120)
    assert win32_get_dcs_client_rect(is_dcs_foreground=lambda _: True) is None

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", None, raising=False)
    assert hac._load_user32() is None

    class _FakeFn:
        argtypes: Any = None
        restype: Any = None

    class _FakeDll:
        GetCursorPos = _FakeFn()
        GetCursorInfo = _FakeFn()
        GetSystemMetrics = _FakeFn()
        SendInput = _FakeFn()
        GetForegroundWindow = _FakeFn()
        GetClientRect = _FakeFn()
        ClientToScreen = _FakeFn()

    monkeypatch.setattr(ctypes, "WinDLL", lambda _n, use_last_error=True: _FakeDll(), raising=False)
    loaded = hac._load_user32()
    assert isinstance(loaded, _FakeDll)


# ---------------------------------------------------------------------------
# Tests: head_aim_cursor.py — HeadAimCursorController full state machine
# ---------------------------------------------------------------------------


def _make_pose_looking_at(
    yaw_deg: float = 0.0,
    pitch_deg: float = 0.0,
    *,
    eye_offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
    cockpit_origin: tuple[float, float, float] = (3.5, 1.1, 0.0),
    phase: str = "simulation",
    menu_open: bool = False,
    fov_deg: float | None = None,
) -> CameraPose:
    yr = math.radians(yaw_deg)
    pr = math.radians(pitch_deg)
    # DCS body frame: X forward, Y up, Z right
    fwd = (math.cos(pr) * math.cos(yr), math.sin(pr), math.cos(pr) * math.sin(yr))
    right = (-math.sin(yr), 0.0, math.cos(yr))
    up = (
        fwd[1] * right[2] - fwd[2] * right[1],
        fwd[2] * right[0] - fwd[0] * right[2],
        fwd[0] * right[1] - fwd[1] * right[0],
    )
    return CameraPose(
        px=cockpit_origin[0] + eye_offset[0],
        py=cockpit_origin[1] + eye_offset[1],
        pz=cockpit_origin[2] + eye_offset[2],
        xx=fwd[0],
        xy=fwd[1],
        xz=fwd[2],
        yx=up[0],
        yy=up[1],
        yz=up[2],
        zx=right[0],
        zy=right[1],
        zz=right[2],
        self_x=0.0,
        self_y=0.0,
        self_z=0.0,
        heading_rad=0.0,
        pitch_rad=0.0,
        bank_rad=0.0,
        phase=phase,
        menu_open=menu_open,
        fov_deg=fov_deg,
    )


class _TestRig:
    def __init__(self) -> None:
        self.t = 0.0
        self.cursor_xy: tuple[int, int] | None = (1720, 720)
        self.rect: tuple[int, int, int, int] | None = (0, 0, 3440, 1440)
        self.visible = True
        self.hotas = HotasState()
        self.moves: list[tuple[int, int]] = []
        self.buttons: list[tuple[str, bool]] = []
        self.wheels: list[int] = []

    def move_cb(self, x: int, y: int) -> None:
        self.moves.append((x, y))
        self.cursor_xy = (x, y)

    def btn_cb(self, btn: str, pressed: bool) -> None:
        self.buttons.append((btn, pressed))

    def wheel_cb(self, delta: int) -> None:
        self.wheels.append(delta)

    def platform(self) -> CursorPlatform:
        return CursorPlatform(
            get_cursor_pos=lambda: self.cursor_xy,
            send_mouse_move=self.move_cb,
            send_mouse_button=self.btn_cb,
            send_mouse_wheel=self.wheel_cb,
            get_dcs_client_rect=lambda: self.rect,
            is_cursor_visible=lambda: self.visible,
            poll_hotas=lambda: self.hotas,
            clock=lambda: self.t,
        )


def _sample_geometry() -> CockpitGeometryMap:
    return CockpitGeometryMap(
        aircraft="FA-18C_hornet",
        seat="pilot",
        cockpit_eye_xyz=(3.5, 1.1, 0.0),
        default_fov_deg=78.0,
        fov_limits=(20.0, 140.0),
        switches=(
            CockpitSwitchEntry(
                connector="pnt_49",
                device_id=23,
                command_id=3001,
                hint="Master Arm Switch",
                kind="switch",
                cx=1.0,
                cy=0.0,
                cz=0.0,
            ),
            CockpitSwitchEntry(
                connector="pnt_345",
                device_id=2,
                command_id=3002,
                hint="Rudder Trim",
                kind="rotary",
                cx=1.0,
                cy=0.0,
                cz=0.35,
            ),
        ),
    )


def test_controller_tap_toggle_momentary_free_aim_and_fov() -> None:
    rig = _TestRig()
    ctrl = HeadAimCursorController(rig.platform(), geometry=_sample_geometry())
    assert ctrl.geometry is not None
    assert ctrl.effective_hfov_deg == 78.0
    assert hac._unit_vec((0.0, 0.0, 0.0)) == (1.0, 0.0, 0.0)

    # Starts OFF, passive gaze still detects pnt_49
    pose_center = _make_pose_looking_at(0.0, 0.0)
    snap0 = ctrl.step(pose_center)
    assert snap0.mode == "off"
    assert snap0.passive_gaze is not None
    assert snap0.passive_gaze.connector == "pnt_49"
    assert rig.moves == []

    # Tap Helmet Aim (< 0.4 s) -> toggles ON
    rig.t = 1.0
    rig.hotas = HotasState(helmet_aim=True)
    snap1 = ctrl.step(pose_center)
    assert snap1.mode == "active"
    assert snap1.snapped is not None
    assert rig.moves[-1] == (1720, 720)
    rig.t = 1.15
    rig.hotas = HotasState(helmet_aim=False)
    snap2 = ctrl.step(pose_center)
    assert snap2.mode == "active"

    # Free aim hold pauses snapping
    rig.hotas = HotasState(free_aim=True)
    rig.t = 1.40
    assert ctrl.step(pose_center).mode == "free_aim"
    rig.hotas = HotasState(free_aim=False)
    rig.t = 1.45
    assert ctrl.step(pose_center).mode == "active"

    # Second short tap toggles OFF
    rig.hotas = HotasState(helmet_aim=True)
    rig.t = 2.0
    ctrl.step(pose_center)
    rig.hotas = HotasState(helmet_aim=False)
    rig.t = 2.1
    assert ctrl.step(pose_center).mode == "off"

    # Hold >= 0.4 s acts as momentary aim (ON while held, OFF on release)
    rig.hotas = HotasState(helmet_aim=True)
    rig.t = 3.0
    assert ctrl.step(pose_center).mode == "active"
    rig.hotas = HotasState(helmet_aim=False)
    rig.t = 3.5
    assert ctrl.step(pose_center).mode == "off"


def test_controller_fov_resolution_precedence() -> None:
    rig = _TestRig()
    ctrl = HeadAimCursorController(
        rig.platform(),
        geometry=_sample_geometry(),
        config=HeadAimConfig(enabled_on_start=True),
    )
    pose_center = _make_pose_looking_at(0.0, 0.0)
    ctrl.set_fov_override(200.0)  # invalid ignored
    ctrl.set_fov_override(65.0)
    rig.t = 1.2
    assert ctrl.step(pose_center).effective_hfov_deg == 65.0
    ctrl.reset_fov()
    rig.t = 1.25
    assert ctrl.step(pose_center).effective_hfov_deg == 78.0
    rig.hotas = HotasState(zoom_norm=0.5)
    rig.t = 1.30
    assert ctrl.step(pose_center).effective_hfov_deg == pytest.approx(80.0)
    rig.t = 1.35
    assert ctrl.step(_make_pose_looking_at(0.0, 0.0, fov_deg=55.0)).effective_hfov_deg == 55.0


def test_controller_mouse_auto_yield_and_resume() -> None:
    rig = _TestRig()
    ctrl = HeadAimCursorController(
        rig.platform(),
        geometry=_sample_geometry(),
        config=HeadAimConfig(enabled_on_start=True, min_cutoff_hz=100.0),
    )
    pose_0 = _make_pose_looking_at(0.0, 0.0)
    rig.t = 0.0
    snap = ctrl.step(pose_0)
    assert snap.mode == "active"
    assert rig.moves[-1] == (1720, 720)

    # Small jitter (<= 6 px) does NOT yield
    rig.cursor_xy = (1723, 720)
    rig.t = 0.05
    assert ctrl.step(pose_0).mode == "active"

    # Start holding left click, then move physical mouse > 6 px -> yields & releases click!
    rig.hotas = HotasState(left_click=True)
    rig.t = 0.10
    assert ctrl.step(pose_0).gesture_locked is True
    assert rig.buttons[-1] == ("left", True)
    rig.cursor_xy = (1800, 720)
    rig.t = 0.15
    snap_y = ctrl.step(pose_0)
    assert snap_y.mode == "yielded"
    assert snap_y.passive_gaze is not None
    assert snap_y.passive_gaze.connector == "pnt_49"
    assert rig.buttons[-1] == ("left", False)
    moves_before = len(rig.moves)

    # While yielded, further physical mouse move resets idle timer
    rig.hotas = HotasState()
    rig.cursor_xy = (1820, 720)
    rig.t = 1.0
    assert ctrl.step(pose_0).mode == "yielded"
    assert len(rig.moves) == moves_before

    # After 2.6 s idle WITHOUT head movement -> stays yielded
    rig.t = 3.6
    assert ctrl.step(pose_0).mode == "yielded"

    # Move head > 4 deg while idle >= 2.5 s -> resumes active!
    pose_turned = _make_pose_looking_at(
        19.0, 0.0
    )  # points right at pnt_345 (atan(0.35) = 19.3 deg)
    rig.t = 3.7
    snap_resumed = ctrl.step(pose_turned)
    assert snap_resumed.mode == "active"
    assert snap_resumed.snapped is not None
    assert snap_resumed.snapped.connector == "pnt_345"

    # Trigger yield again, then reclaim immediately via Helmet Aim tap!
    rig.cursor_xy = (100, 100)
    rig.t = 4.0
    assert ctrl.step(pose_turned).mode == "yielded"
    rig.hotas = HotasState(helmet_aim=True)
    rig.t = 4.1
    assert ctrl.step(pose_turned).mode == "active"
    rig.hotas = HotasState(helmet_aim=False)
    rig.t = 4.2
    assert ctrl.step(pose_turned).mode == "active"

    # get_cursor_pos returning None does not crash
    rig.cursor_xy = None
    rig.t = 4.3
    assert ctrl.step(pose_turned).mode == "active"


def test_controller_gesture_lock_clicks_and_wheel() -> None:
    rig = _TestRig()
    ctrl = HeadAimCursorController(
        rig.platform(),
        geometry=_sample_geometry(),
        config=HeadAimConfig(enabled_on_start=True, min_cutoff_hz=100.0),
    )
    pose_0 = _make_pose_looking_at(0.0, 0.0)
    rig.t = 0.0
    ctrl.step(pose_0)

    # Independent left & right click press/hold/release
    rig.hotas = HotasState(left_click=True, right_click=True)
    rig.t = 0.05
    snap = ctrl.step(pose_0)
    assert snap.gesture_locked is True
    assert ("left", True) in rig.buttons
    assert ("right", True) in rig.buttons

    # Head turns 8 deg (< 12 deg gesture_break_deg) -> gesture lock holds pnt_49!
    rig.t = 0.10
    snap_hold = ctrl.step(_make_pose_looking_at(8.0, 0.0))
    assert snap_hold.snapped is not None
    assert snap_hold.snapped.connector == "pnt_49"

    # Head turns 25 deg (> 12 deg) -> immediately releases BOTH held clicks and latches off!
    rig.t = 0.15
    snap_break = ctrl.step(_make_pose_looking_at(25.0, 0.0))
    assert snap_break.snapped is None
    assert ("left", False) in rig.buttons
    assert ("right", False) in rig.buttons

    # Looking back at pnt_49 while buttons still held does NOT re-trigger until released!
    btn_count = len(rig.buttons)
    rig.t = 0.20
    ctrl.step(pose_0)
    assert len(rig.buttons) == btn_count

    # Release and re-press works; also test normal release of left & right
    rig.hotas = HotasState()
    rig.t = 0.25
    ctrl.step(pose_0)
    rig.hotas = HotasState(left_click=True)
    rig.t = 0.30
    ctrl.step(pose_0)
    rig.hotas = HotasState(left_click=False, right_click=True)
    rig.t = 0.35
    ctrl.step(pose_0)
    rig.hotas = HotasState()
    rig.t = 0.40
    ctrl.step(pose_0)
    assert rig.buttons[-4:] == [("left", True), ("left", False), ("right", True), ("right", False)]


def test_controller_wheel_repeat_and_cursor_visibility() -> None:
    rig = _TestRig()
    ctrl = HeadAimCursorController(
        rig.platform(),
        geometry=_sample_geometry(),
        config=HeadAimConfig(enabled_on_start=True, min_cutoff_hz=100.0),
    )
    pose_0 = _make_pose_looking_at(0.0, 0.0)
    rig.t = 0.0
    ctrl.step(pose_0)

    # Wheel up step + hold-to-repeat + wheel down + simultaneous cancels
    rig.hotas = HotasState(wheel_up=True)
    rig.t = 1.0
    ctrl.step(pose_0)
    assert rig.wheels == [120]
    rig.t = 1.15
    ctrl.step(pose_0)
    assert rig.wheels == [120]
    rig.t = 1.35
    ctrl.step(pose_0)
    assert rig.wheels == [120, 120]
    rig.hotas = HotasState(wheel_down=True)
    rig.t = 1.40
    ctrl.step(pose_0)
    assert rig.wheels == [120, 120, -120]
    rig.hotas = HotasState(wheel_up=True, wheel_down=True)
    rig.t = 1.50
    ctrl.step(pose_0)
    assert rig.wheels == [120, 120, -120]

    # Hidden cursor prevents clicks without toggling LAlt+C
    rig.visible = False
    rig.hotas = HotasState(left_click=True, wheel_up=True)
    btn_before = len(rig.buttons)
    whl_before = len(rig.wheels)
    rig.t = 1.60
    ctrl.step(pose_0)
    assert len(rig.buttons) == btn_before
    assert len(rig.wheels) == whl_before


def test_controller_safety_gates_offscreen_and_auto_off() -> None:
    rig = _TestRig()
    ctrl = HeadAimCursorController(
        rig.platform(),
        geometry=_sample_geometry(),
        config=HeadAimConfig(
            enabled_on_start=True,
            min_cutoff_hz=100.0,
            auto_off_no_snap_s=5.0,
        ),
    )
    pose_0 = _make_pose_looking_at(0.0, 0.0)
    rig.t = 2.0
    assert ctrl.step(_make_pose_looking_at(0.0, 0.0, menu_open=True)).mode == "paused"
    rig.t = 2.05
    assert ctrl.step(_make_pose_looking_at(0.0, 0.0, phase="menu")).mode == "paused"
    rig.t = 2.10
    assert (
        ctrl.step(_make_pose_looking_at(0.0, 0.0, eye_offset=(12.0, 0.0, 0.0))).inside_cockpit
        is False
    )
    rig.rect = None
    rig.t = 2.15
    assert ctrl.step(pose_0).mode == "paused"
    rig.rect = (0, 0, 3440, 1440)

    # Brief pose=None within tracking_timeout_s vs stale past timeout
    rig.t = 2.20
    ctrl.step(pose_0)
    rig.t = 2.30
    assert ctrl.step(None).mode == "paused"
    rig.t = 3.50
    assert ctrl.step(None).mode == "paused"

    # Clear latch after tracking drop, then test off-screen projection while gesture-locked
    rig.hotas = HotasState()
    rig.t = 3.90
    ctrl.step(pose_0)
    rig.hotas = HotasState(left_click=True)
    rig.t = 4.0
    ctrl.step(pose_0)
    rig.t = 4.05
    snap_offscreen = ctrl.step(_make_pose_looking_at(10.0, 0.0, fov_deg=5.0))
    assert snap_offscreen.snapped is not None
    assert snap_offscreen.cursor_screen_xy is None
    rig.hotas = HotasState()

    # Auto-off after 5.0 s with no snap (including intermediate tick before threshold)
    pose_away = _make_pose_looking_at(60.0, 0.0)
    rig.t = 5.0
    assert ctrl.step(pose_away).mode == "active"
    rig.t = 7.0
    assert ctrl.step(pose_away).mode == "active"
    rig.t = 10.5
    assert ctrl.step(pose_away).mode == "off"

    # Off-mode safety paths: pose=None, menu_open, outside cockpit, set_geometry(None), close
    rig.t = 11.0
    assert ctrl.step(None).mode == "off"
    assert ctrl.step(_make_pose_looking_at(0.0, 0.0, menu_open=True)).mode == "off"
    assert ctrl.step(_make_pose_looking_at(0.0, 0.0, eye_offset=(5.0, 0.0, 0.0))).mode == "off"
    ctrl.set_geometry(None)
    ctrl.reset_fov()
    assert ctrl.effective_hfov_deg == 75.0
    assert ctrl.step(pose_0).mode == "off"
    ctrl.close()


def test_controller_no_geometry_and_disabled_auto_off() -> None:
    rig = _TestRig()
    ctrl_empty = HeadAimCursorController(rig.platform())
    assert ctrl_empty.geometry is None
    ctrl_no_auto = HeadAimCursorController(
        rig.platform(),
        geometry=_sample_geometry(),
        config=HeadAimConfig(enabled_on_start=True, auto_off_no_snap_s=0.0),
    )
    pose_away = _make_pose_looking_at(60.0, 0.0)
    rig.t = 20.0
    assert ctrl_no_auto.step(None).mode == "paused"
    rig.t = 21.0
    assert ctrl_no_auto.step(pose_away).mode == "active"
    rig.t = 100.0
    assert ctrl_no_auto.step(pose_away).mode == "active"
