# SPDX-License-Identifier: GPL-3.0-or-later
"""Clean-room DCS World .EDM v10 cockpit switch geometry loader and JSON cache."""

from __future__ import annotations

import json
import math
import re
import struct
from pathlib import Path
from typing import Any, Literal

from dcsctl.adapters.dcs_paths import local_data_dir
from dcsctl.core.models import StrictModel

SwitchKind = Literal["switch", "rotary", "button", "unknown"]

_IDENT_MAT4: tuple[float, ...] = (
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
    0.0,
    0.0,
    0.0,
    1.0,
)
_EDM_INITIAL_READ_BYTES = 4 * 1024 * 1024
_EDM_MAX_NODES = 100_000
_EDM_MAX_CONNECTORS = 20_000
_DEFAULT_FOV_DEG = 75.0
_DEFAULT_FOV_LIMITS = (20.0, 140.0)
_DEFAULT_EYE_XYZ = (0.0, 0.0, 0.0)

_AIRCRAFT_MODULE_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    "FA-18C_hornet": ("FA-18C", ("Cockpit/Shape/Cockpit_F-18C.EDM",)),
    "FA-18C": ("FA-18C", ("Cockpit/Shape/Cockpit_F-18C.EDM",)),
    "F-16C_50": ("F-16C", ("Cockpit/Shape/Cockpit_F-16C.EDM",)),
    "F-16C": ("F-16C", ("Cockpit/Shape/Cockpit_F-16C.EDM",)),
    "F-14B": ("F14", ("Shapes/F14B_Cockpit.edm",)),
    "F-14BU": ("F14", ("Shapes/F14B_Cockpit.edm",)),
    "F-14A-135-GR": ("F14", ("Shapes/F14A_Cockpit.edm", "Shapes/F14B_Cockpit.edm")),
    "F-14A-135-GR-Early": ("F14", ("Shapes/F14A_Early_Cockpit.edm", "Shapes/F14A_Cockpit.edm")),
    "P-51D": (
        "P-51D",
        ("Cockpit/Shape/Cockpit_P-51D-30-NA.edm", "Cockpit/Shape/Cockpit_P-51D-25-NA.edm"),
    ),
    "P-51D-30-NA": ("P-51D", ("Cockpit/Shape/Cockpit_P-51D-30-NA.edm",)),
    "P-51D-25-NA": ("P-51D", ("Cockpit/Shape/Cockpit_P-51D-25-NA.edm",)),
    "TF-51D": ("TF-51D", ("Cockpit/Shape/Cockpit_TF-51D.edm",)),
}

_FALLBACK_VIEWS_MOD: dict[str, str] = {
    "P-51D": "TF-51D",
}

_SEAT_INDEX_NAMES: dict[int, str] = {
    1: "pilot",
    2: "rio",
}

_ANIM_NODE_TYPES = frozenset(
    {
        "model::ArgRotationNode",
        "model::ArgPositionNode",
        "model::ArgAnimationNode",
        "model::ArgScaleNode",
        "model::ArgAnimatedBone",
    }
)

_SCALAR_PROP_SIZES: dict[str, int] = {
    "model::Property<unsigned int>": 4,
    "model::Property<int>": 4,
    "model::Property<float>": 4,
    "model::Property<bool>": 1,
    "model::Property<osg::Vec2f>": 8,
    "model::Property<osg::Vec3f>": 12,
    "model::Property<osg::Vec4f>": 16,
}

_CLICK_ENTRY_START_RE = re.compile(r'elements\s*\[\s*["\']([A-Za-z0-9_.-]{1,80})["\']\s*\]\s*=\s*')
_DEVICE_ASSIGN_RE = re.compile(r'devices\s*\[\s*["\']([^"\']+)["\']\s*\]\s*=\s*([^\n;]+)')
_CMD_KV_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(counter[23]?\s*\(\s*\)|start_command\s*\+\s*\d+|-?\d+)"
)
_CMD_BRACKET_RE = re.compile(
    r'^([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*["\']([^"\']+)["\']\s*\]\s*=\s*(counter[23]?\s*\(\s*\)|start_command\s*\+\s*\d+|-?\d+)'
)
_CMD_LOOP_RE = re.compile(r"^for\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\d+)\s*,\s*(\d+)\s+do\b")
_CMD_LOOP_ASSIGN_RE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*["\']([^"\']+)["\']\s*\.\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\]\s*='
)
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


class CockpitSwitchEntry(StrictModel):
    """Static 3D cockpit switch entry aligned with a seat-local cockpit origin."""

    connector: str
    device_id: int
    command_id: int
    hint: str
    kind: SwitchKind
    cx: float
    cy: float
    cz: float


class CockpitGeometryMap(StrictModel):
    """Compiled cockpit switch map and camera metadata for one aircraft seat."""

    aircraft: str
    seat: str
    cockpit_eye_xyz: tuple[float, float, float]
    default_fov_deg: float
    fov_limits: tuple[float, float]
    switches: tuple[CockpitSwitchEntry, ...]


class _EdmError(Exception):
    """Internal sentinel for malformed or truncated EDM v10 data."""


class _BinaryReader:
    """Bounds-checked little-endian binary reader for EDM v10 buffers."""

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos

    def _require(self, count: int) -> None:
        if count < 0 or self.pos + count > len(self.data):
            raise _EdmError("Truncated EDM buffer.")

    def skip(self, count: int) -> None:
        self._require(count)
        self.pos += count

    def u16(self) -> int:
        self._require(2)
        val = int(struct.unpack_from("<H", self.data, self.pos)[0])
        self.pos += 2
        return val

    def u32(self) -> int:
        self._require(4)
        val = int(struct.unpack_from("<I", self.data, self.pos)[0])
        self.pos += 4
        return val

    def u32_seq(self, count: int) -> tuple[int, ...]:
        self._require(count * 4)
        vals = struct.unpack_from(f"<{count}I", self.data, self.pos)
        self.pos += count * 4
        return tuple(int(v) for v in vals)

    def f64_seq(self, count: int) -> tuple[float, ...]:
        self._require(count * 8)
        vals = struct.unpack_from(f"<{count}d", self.data, self.pos)
        self.pos += count * 8
        return tuple(float(v) for v in vals)

    def inline_str(self) -> str:
        length = self.u32()
        self._require(length)
        raw = self.data[self.pos : self.pos + length]
        self.pos += length
        return raw.decode("latin1")

    def lut_str(self, strings: list[str]) -> str:
        idx = self.u32()
        if idx >= len(strings):
            raise _EdmError(f"String table index out of range: {idx}")
        return strings[idx]


def _mat4_mul(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    out = [0.0] * 16
    for row in range(4):
        ar0, ar1, ar2, ar3 = a[row * 4 : row * 4 + 4]
        base = row * 4
        for col in range(4):
            out[base + col] = ar0 * b[col] + ar1 * b[4 + col] + ar2 * b[8 + col] + ar3 * b[12 + col]
    return tuple(out)


def _quat_to_mat4(q: tuple[float, ...]) -> tuple[float, ...]:
    qx, qy, qz, qw = q
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    return (
        1.0 - 2.0 * (yy + zz),
        2.0 * (xy + wz),
        2.0 * (xz - wy),
        0.0,
        2.0 * (xy - wz),
        1.0 - 2.0 * (xx + zz),
        2.0 * (yz + wx),
        0.0,
        2.0 * (xz + wy),
        2.0 * (yz - wx),
        1.0 - 2.0 * (xx + yy),
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    )


def _trs_to_mat4(
    pos: tuple[float, ...],
    q1: tuple[float, ...],
    q2: tuple[float, ...],
    scale: tuple[float, ...],
) -> tuple[float, ...]:
    q2_inv = (-q2[0], -q2[1], -q2[2], q2[3])
    s_mat = (
        scale[0],
        0.0,
        0.0,
        0.0,
        0.0,
        scale[1],
        0.0,
        0.0,
        0.0,
        0.0,
        scale[2],
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    )
    t_mat = (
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
        pos[0],
        pos[1],
        pos[2],
        1.0,
    )
    m_scale = _mat4_mul(_mat4_mul(_quat_to_mat4(q2_inv), s_mat), _quat_to_mat4(q2))
    return _mat4_mul(_mat4_mul(m_scale, _quat_to_mat4(q1)), t_mat)


def _skip_edm_props(reader: _BinaryReader, strings: list[str]) -> None:
    count = reader.u32()
    for _ in range(count):
        prop_type = reader.lut_str(strings)
        reader.lut_str(strings)
        fixed = _SCALAR_PROP_SIZES.get(prop_type)
        if fixed is not None:
            reader.skip(fixed)
        elif prop_type == "model::Property<std::string>":
            reader.inline_str()
        else:
            raise _EdmError(f"Unsupported EDM property type: {prop_type}")


def _read_edm_anim_matrix(reader: _BinaryReader, include_bone_inv: bool) -> tuple[float, ...]:
    base = reader.f64_seq(16)
    pos3 = reader.f64_seq(3)
    q1 = reader.f64_seq(4)
    q2 = reader.f64_seq(4)
    scale3 = reader.f64_seq(3)
    for key_bytes in (32, 40):
        track_count = reader.u32()
        for _ in range(track_count):
            reader.u32()
            keys = reader.u32()
            reader.skip(keys * key_bytes)
    scale_tracks = reader.u32()
    for _ in range(scale_tracks):
        reader.u32()
        q_keys = reader.u32()
        reader.skip(q_keys * 40)
        s_keys = reader.u32()
        reader.skip(s_keys * 32)
    if include_bone_inv:
        reader.skip(128)
    return _mat4_mul(_trs_to_mat4(pos3, q1, q2, scale3), base)


def _read_edm_node_matrix(reader: _BinaryReader, strings: list[str]) -> tuple[float, ...]:
    node_type = reader.lut_str(strings)
    reader.inline_str()
    reader.u32()
    _skip_edm_props(reader, strings)
    if node_type == "model::Node":
        return _IDENT_MAT4
    if node_type == "model::TransformNode":
        return reader.f64_seq(16)
    if node_type == "model::Bone":
        mat = reader.f64_seq(16)
        reader.skip(128)
        return mat
    if node_type == "model::ArgVisibilityNode":
        vis_tracks = reader.u32()
        for _ in range(vis_tracks):
            reader.u32()
            ranges = reader.u32()
            reader.skip(ranges * 16)
        return _IDENT_MAT4
    if node_type in _ANIM_NODE_TYPES:
        return _read_edm_anim_matrix(reader, node_type == "model::ArgAnimatedBone")
    raise _EdmError(f"Unsupported EDM scene node type: {node_type}")


def _compose_world_pos(
    node_idx: int,
    mats: list[tuple[float, ...]],
    parents: tuple[int, ...],
) -> tuple[float, float, float] | None:
    node_count = len(mats)
    if node_idx >= node_count:
        return None
    acc = _IDENT_MAT4
    cur = node_idx
    visited: set[int] = set()
    while cur < node_count and cur not in visited:
        visited.add(cur)
        acc = _mat4_mul(acc, mats[cur])
        parent = parents[cur]
        if parent in {0xFFFFFFFF, cur}:
            break
        cur = parent
    cx, cy, cz = acc[12], acc[13], acc[14]
    if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(cz)):
        return None
    return (cx, cy, cz)


def _parse_edm_bytes(data: bytes) -> dict[str, tuple[float, float, float]]:
    if len(data) < 9 or data[:3] != b"EDM":
        raise _EdmError("Not an EDM file.")
    reader = _BinaryReader(data, pos=3)
    version = reader.u16()
    if version != 10:
        raise _EdmError(f"Unsupported EDM version: {version}")
    lut_size = reader.u32()
    reader._require(lut_size)
    lut_end = reader.pos + lut_size
    strings = [chunk.decode("latin1") for chunk in data[reader.pos : lut_end].split(b"\x00")]
    if "model::Node" not in strings:
        raise _EdmError("EDM string table missing model::Node.")
    node_type_idx = strings.index("model::Node")
    root_node_pat = struct.pack("<IIII", node_type_idx, 0, 0, 0)
    nodes_start = data.find(root_node_pat, lut_end)
    if nodes_start < lut_end + 4:
        raise _EdmError("Could not locate EDM scene graph.")
    node_count = int(struct.unpack_from("<I", data, nodes_start - 4)[0])
    if node_count == 0 or node_count > _EDM_MAX_NODES:
        raise _EdmError(f"Unreasonable EDM node count: {node_count}")
    reader.pos = nodes_start
    mats = [_read_edm_node_matrix(reader, strings) for _ in range(node_count)]
    parents = reader.u32_seq(node_count)
    section_count = reader.u32()
    out: dict[str, tuple[float, float, float]] = {}
    for _ in range(section_count):
        section_name = reader.lut_str(strings)
        item_count = reader.u32()
        if section_name != "CONNECTORS":
            break
        if item_count > _EDM_MAX_CONNECTORS:
            raise _EdmError(f"Unreasonable connector count: {item_count}")
        for _ in range(item_count):
            reader.lut_str(strings)
            cname = reader.inline_str()
            reader.u32()
            _skip_edm_props(reader, strings)
            parent_idx = reader.u32()
            reader.u32()
            xyz = _compose_world_pos(parent_idx, mats, parents)
            if cname and xyz is not None:
                out[cname] = xyz
        break
    return out


def parse_edm_connectors(edm_path: Path) -> dict[str, tuple[float, float, float]]:
    """Parse EDM v10 scene-graph connectors into rest-pose cockpit-local ``(x, y, z)``."""
    try:
        file_size = edm_path.stat().st_size
        with edm_path.open("rb") as fh:
            prefix = fh.read(min(file_size, _EDM_INITIAL_READ_BYTES))
    except OSError:
        return {}
    try:
        return _parse_edm_bytes(prefix)
    except _EdmError:
        if len(prefix) >= file_size:
            return {}
    try:
        full_data = edm_path.read_bytes()
        return _parse_edm_bytes(full_data)
    except (OSError, _EdmError):
        return {}


def _strip_lua_comments(text: str) -> str:
    no_blocks = re.sub(r"--\[\[.*?\]\]", "", text, flags=re.DOTALL)
    out_lines: list[str] = []
    for line in no_blocks.splitlines():
        in_sq = False
        in_dq = False
        escaped = False
        cut = len(line)
        for idx, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if ch == "\\" and (in_sq or in_dq):
                escaped = True
                continue
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif (
                ch == "-"
                and not in_sq
                and not in_dq
                and idx + 1 < len(line)
                and line[idx + 1] == "-"
            ):
                cut = idx
                break
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _parse_devices_lua(devices_lua_path: Path) -> dict[str, int]:
    try:
        raw = devices_lua_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    clean = _strip_lua_comments(raw)
    count = 0
    m_init = re.search(r"\bcount\s*=\s*(\d+)", clean)
    if m_init:
        count = int(m_init.group(1))
    devices: dict[str, int] = {}
    for match in _DEVICE_ASSIGN_RE.finditer(clean):
        name, rhs = match.group(1).strip(), match.group(2).strip()
        if "counter" in rhs:
            count += 1
            devices[name] = count
        else:
            m_num = re.search(r"-?\d+", rhs)
            if m_num:
                devices[name] = int(m_num.group(0))
    return devices


def _parse_command_defs_lua(command_defs_path: Path) -> dict[str, int]:
    try:
        raw = command_defs_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    clean = _strip_lua_comments(raw)
    start_cmd = 3000
    m_start = re.search(r"\bstart_command\s*=\s*(\d+)", clean)
    if m_start:
        start_cmd = int(m_start.group(1))
    counts = {"counter": start_cmd, "counter2": 10100, "counter3": start_cmd}
    commands: dict[str, int] = {}
    cur_table: str | None = None
    brace_depth = 0
    lines = clean.splitlines()
    idx = 0
    while idx < len(lines):
        stripped = lines[idx].strip()
        idx += 1
        if not stripped:
            continue
        if cur_table is None:
            m_loop = _CMD_LOOP_RE.match(stripped)
            if m_loop:
                idx = _consume_command_loop(lines, idx, m_loop, counts, commands)
                continue
        cur_table, brace_depth = _step_command_defs_line(
            stripped, cur_table, brace_depth, start_cmd, counts, commands
        )
    return commands


def _consume_command_loop(
    lines: list[str],
    start_idx: int,
    m_loop: re.Match[str],
    counts: dict[str, int],
    commands: dict[str, int],
) -> int:
    loop_var, lo, hi = m_loop.group(1), int(m_loop.group(2)), int(m_loop.group(3))
    body: list[str] = []
    idx = start_idx
    while idx < len(lines):
        line = lines[idx].strip()
        idx += 1
        if line == "end":
            break
        body.append(line)
    targets = [
        (m.group(1), m.group(2))
        for line in body
        for m in _CMD_LOOP_ASSIGN_RE.finditer(line)
        if m.group(3) == loop_var
    ]
    if targets and 0 <= hi - lo <= 500:
        for num in range(lo, hi + 1):
            counts["counter"] += 1
            val = counts["counter"]
            for tbl, prefix in targets:
                commands[f"{tbl}.{prefix}{num}"] = val
    return idx


def _step_top_level_cmd_line(
    stripped: str,
    start_cmd: int,
    counts: dict[str, int],
    commands: dict[str, int],
) -> tuple[str | None, int]:
    m_reset = re.match(r"(?:local\s+)?count\s*=\s*(start_command(?:\s*\+\s*\d+)?|\d+)", stripped)
    if m_reset:
        val = m_reset.group(1)
        counts["counter"] = (
            _eval_cmd_rhs(val, start_cmd, counts)
            if "+" in val
            else (start_cmd if val == "start_command" else int(val))
        )
        return (None, 0)
    m_br = _CMD_BRACKET_RE.match(stripped)
    if m_br:
        commands[f"{m_br.group(1)}.{m_br.group(2)}"] = _eval_cmd_rhs(
            m_br.group(3).strip(), start_cmd, counts
        )
        return (None, 0)
    m_tbl = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\{.*)?$", stripped)
    if not m_tbl:
        return (None, 0)
    tail = m_tbl.group(2)
    if tail is None:
        return (m_tbl.group(1), 0)
    depth = tail.count("{") - tail.count("}")
    return (m_tbl.group(1), depth) if depth > 0 else (None, 0)


def _step_command_defs_line(  # noqa: PLR0913, PLR0917
    stripped: str,
    cur_table: str | None,
    brace_depth: int,
    start_cmd: int,
    counts: dict[str, int],
    commands: dict[str, int],
) -> tuple[str | None, int]:
    if cur_table is None:
        return _step_top_level_cmd_line(stripped, start_cmd, counts, commands)
    if brace_depth == 0:
        depth = stripped.count("{") - stripped.count("}") if "{" in stripped else 0
        return (cur_table, depth) if depth > 0 else (None, 0)
    for match in _CMD_KV_RE.finditer(stripped):
        key, rhs = match.group(1), match.group(2).strip()
        commands[f"{cur_table}.{key}"] = _eval_cmd_rhs(rhs, start_cmd, counts)
    next_depth = brace_depth + stripped.count("{") - stripped.count("}")
    return (cur_table, next_depth) if next_depth > 0 else (None, 0)


def _eval_cmd_rhs(rhs: str, start_cmd: int, counts: dict[str, int]) -> int:
    if rhs.startswith("counter3"):
        counts["counter3"] += 1
        return counts["counter3"]
    if rhs.startswith("counter2"):
        counts["counter2"] += 1
        return counts["counter2"]
    if rhs.startswith("counter"):
        counts["counter"] += 1
        return counts["counter"]
    if rhs.startswith("start_command"):
        return start_cmd + int(rhs.split("+", 1)[1].strip())
    return int(rhs)


def _extract_balanced(text: str, start_idx: int, open_ch: str, close_ch: str) -> tuple[str, int]:
    depth = 0
    in_sq = False
    in_dq = False
    escaped = False
    for idx in range(start_idx, len(text)):
        ch = text[idx]
        if escaped:
            escaped = False
            continue
        if ch == "\\" and (in_sq or in_dq):
            escaped = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return (text[start_idx + 1 : idx], idx + 1)
    return ("", len(text))


def _split_top_level_args(text: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    in_sq = False
    in_dq = False
    escaped = False
    start = 0
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and (in_sq or in_dq):
            escaped = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch in "({[":
                depth += 1
            elif ch in ")}]":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                parts.append(text[start:idx].strip())
                start = idx + 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _extract_quoted_hint(expr: str) -> str:
    match = re.search(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'', expr)
    if not match:
        return ""
    raw = match.group(1) if match.group(1) is not None else match.group(2)
    return raw.strip()


def _resolve_device_id(expr: str, devices: dict[str, int]) -> int:
    cleaned = expr.strip()
    m_dot = re.search(r"devices\.([A-Za-z_][A-Za-z0-9_]*)", cleaned)
    if m_dot:
        return devices.get(m_dot.group(1), 0)
    m_idx = re.search(r'devices\s*\[\s*["\']([^"\']+)["\']\s*\]', cleaned)
    if m_idx:
        return devices.get(m_idx.group(1), 0)
    m_int = re.fullmatch(r"-?\d+", cleaned)
    if m_int:
        return int(cleaned)
    return 0


def _resolve_command_id(expr: str, commands: dict[str, int]) -> int:
    cleaned = expr.strip()
    m_ref = re.search(r"([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)", cleaned)
    if m_ref:
        return commands.get(m_ref.group(1), 0)
    m_int = re.search(r"\b(\d+)\b", cleaned)
    if m_int:
        return int(m_int.group(1))
    return 0


def _classify_fn_kind(fn_name: str) -> SwitchKind:
    low = fn_name.lower()
    if any(tok in low for tok in ("axis", "multiposition", "rotary", "knob", "potentiometer")):
        return "rotary"
    if "button" in low and "tumb" not in low:
        return "button"
    if any(tok in low for tok in ("tumb", "switch", "cover", "lever", "handle", "springloaded")):
        return "switch"
    return "unknown"


def _classify_table_kind(body: str) -> SwitchKind:
    m_cls = re.search(r"\bclass\s*=\s*\{([^}]*)\}", body)
    if not m_cls:
        return "unknown"
    cls_text = m_cls.group(1)
    if "LEV" in cls_text and "TUMB" not in cls_text and "BTN" not in cls_text:
        return "rotary"
    if "BTN" in cls_text and "TUMB" not in cls_text:
        return "button"
    if "TUMB" in cls_text or "LEV" in cls_text:
        return "switch"
    return "unknown"


def _parse_clickable_table(
    body: str,
    devices: dict[str, int],
    commands: dict[str, int],
) -> tuple[int, int, str, SwitchKind]:
    m_hint = re.search(r"\bhint\s*=\s*([^\n,]+)", body)
    hint = _extract_quoted_hint(m_hint.group(1)) if m_hint else ""
    m_dev = re.search(r"\bdevice\s*=\s*([^\n,]+)", body)
    dev_id = _resolve_device_id(m_dev.group(1), devices) if m_dev else 0
    m_act = re.search(r"\baction\s*=\s*\{([^}]*)\}", body)
    cmd_id = 0
    if m_act:
        first_act = _split_top_level_args(m_act.group(1))
        if first_act:
            cmd_id = _resolve_command_id(first_act[0], commands)
    return (dev_id, cmd_id, hint, _classify_table_kind(body))


def _parse_clickable_entries_with_seats(
    clickable_lua_path: Path,
    devices_lua_path: Path | None = None,
) -> tuple[dict[str, tuple[int, int, str, SwitchKind]], dict[str, frozenset[str]]]:
    try:
        raw = clickable_lua_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ({}, {})
    dev_path = devices_lua_path or (clickable_lua_path.parent / "devices.lua")
    devices = _parse_devices_lua(dev_path) if dev_path.is_file() else {}
    cmd_path = clickable_lua_path.parent / "command_defs.lua"
    commands = _parse_command_defs_lua(cmd_path) if cmd_path.is_file() else {}
    clean = _strip_lua_comments(raw)
    out: dict[str, tuple[int, int, str, SwitchKind]] = {}
    seats: dict[str, frozenset[str]] = {}
    for match in _CLICK_ENTRY_START_RE.finditer(clean):
        elem = match.group(1)
        if elem in out:
            continue
        rhs_start = match.end()
        entry, seat_set = _parse_one_clickable_rhs(clean, rhs_start, devices, commands)
        if entry is not None:
            out[elem] = entry
            seats[elem] = seat_set
    return (out, seats)


def _extract_seat_access(text: str) -> frozenset[str]:
    if re.search(r"\brio_only\b", text):
        return frozenset({"rio"})
    if re.search(r"\bpilot_only\b", text):
        return frozenset({"pilot"})
    return frozenset({"pilot", "rio"})


def _parse_one_clickable_rhs(
    clean: str,
    rhs_start: int,
    devices: dict[str, int],
    commands: dict[str, int],
) -> tuple[tuple[int, int, str, SwitchKind] | None, frozenset[str]]:
    if rhs_start >= len(clean):
        return (None, frozenset({"pilot", "rio"}))
    if clean[rhs_start] == "{":
        body, _ = _extract_balanced(clean, rhs_start, "{", "}")
        return (_parse_clickable_table(body, devices, commands), _extract_seat_access(body))
    m_fn = re.match(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(", clean[rhs_start:])
    if not m_fn:
        return (None, frozenset({"pilot", "rio"}))
    fn_name = m_fn.group(1)
    open_idx = rhs_start + m_fn.end() - 1
    arg_blob, _ = _extract_balanced(clean, open_idx, "(", ")")
    args = _split_top_level_args(arg_blob)
    if not args:
        return (None, frozenset({"pilot", "rio"}))
    hint = _extract_quoted_hint(args[0])
    dev_id = _resolve_device_id(args[1], devices) if len(args) > 1 else 0
    cmd_id = _resolve_command_id(args[2], commands) if len(args) > 2 else 0
    return ((dev_id, cmd_id, hint, _classify_fn_kind(fn_name)), _extract_seat_access(arg_blob))


def parse_clickable_connectors(
    clickable_lua_path: Path,
    devices_lua_path: Path | None = None,
) -> dict[str, tuple[int, int, str, SwitchKind]]:
    """Parse ``clickabledata.lua`` elements into ``(device_id, command_id, hint, kind)``."""
    entries, _ = _parse_clickable_entries_with_seats(clickable_lua_path, devices_lua_path)
    return entries


def _parse_float_tuple(text: str, expected: int) -> tuple[float, ...] | None:
    nums = [float(m.group(0)) for m in _NUM_RE.finditer(text)]
    if len(nums) < expected:
        return None
    return tuple(nums[:expected])


def _parse_snapview_default_fovs(clean: str) -> dict[int, float]:
    fallback = _DEFAULT_FOV_DEG
    m_hpd = re.search(r"tab\.viewAngle\s*=\s*tab\.viewAngle\s*or\s*(\d+(?:\.\d+)?)", clean)
    if m_hpd:
        fallback = float(m_hpd.group(1))
    fovs: dict[int, float] = {}
    m_sv = re.search(r"\bSnapViews\s*=\s*\{", clean)
    if not m_sv:
        return {1: fallback} if m_hpd else {}
    sv_body, _ = _extract_balanced(clean, m_sv.end() - 1, "{", "}")
    idx = 0
    while idx < len(sv_body):
        m_seat = re.search(r"\[\s*(\d+)\s*\]\s*=\s*\{", sv_body[idx:])
        if not m_seat:
            break
        seat_num = int(m_seat.group(1))
        seat_open = idx + m_seat.end() - 1
        seat_body, next_idx = _extract_balanced(sv_body, seat_open, "{", "}")
        idx = next_idx
        fovs[seat_num] = _extract_slot13_fov(seat_body, fallback)
    return fovs


def _extract_slot13_fov(seat_body: str, fallback: float) -> float:
    m_13 = re.search(r"\[\s*13\s*\]\s*=\s*(?:head_pos_default\s*\(\s*)?\{", seat_body)
    if not m_13:
        return fallback
    slot_body, _ = _extract_balanced(seat_body, m_13.end() - 1, "{", "}")
    m_va = re.search(r"\bviewAngle\s*=\s*(\d+(?:\.\d+)?)", slot_body)
    return float(m_va.group(1)) if m_va else fallback


def parse_views_metadata(
    views_lua_path: Path,
) -> dict[str, tuple[tuple[float, float, float], float, tuple[float, float]]]:
    """Parse ``CockpitLocalPoint``, default ``viewAngle``, and ``CameraViewAngleLimits`` per seat."""
    try:
        raw = views_lua_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    clean = _strip_lua_comments(raw)
    m_vs = re.search(r"\bViewSettings\s*=\s*\{", clean)
    if not m_vs:
        return {}
    vs_body, _ = _extract_balanced(clean, m_vs.end() - 1, "{", "}")
    m_cpt = re.search(r"\bCockpit\s*=\s*\{", vs_body)
    if not m_cpt:
        return {}
    cpt_body, _ = _extract_balanced(vs_body, m_cpt.end() - 1, "{", "}")
    snap_fovs = _parse_snapview_default_fovs(clean)
    result: dict[str, tuple[tuple[float, float, float], float, tuple[float, float]]] = {}
    idx = 0
    while idx < len(cpt_body):
        m_seat = re.search(r"\[\s*(\d+)\s*\]\s*=\s*\{", cpt_body[idx:])
        if not m_seat:
            break
        seat_num = int(m_seat.group(1))
        seat_open = idx + m_seat.end() - 1
        seat_body, next_idx = _extract_balanced(cpt_body, seat_open, "{", "}")
        idx = next_idx
        seat_name = _SEAT_INDEX_NAMES.get(seat_num, f"seat_{seat_num}")
        eye_xyz = _extract_cockpit_local_point(seat_body)
        limits = _extract_fov_limits(seat_body)
        fov = snap_fovs.get(seat_num, snap_fovs.get(1, _DEFAULT_FOV_DEG))
        result[seat_name] = (eye_xyz, fov, limits)
    return result


def _extract_cockpit_local_point(seat_body: str) -> tuple[float, float, float]:
    m_clp = re.search(r"\bCockpitLocalPoint\s*=\s*\{([^}]*)\}", seat_body)
    if m_clp:
        vals = _parse_float_tuple(m_clp.group(1), 3)
        if vals is not None:
            return (vals[0], vals[1], vals[2])
    return _DEFAULT_EYE_XYZ


def _extract_fov_limits(seat_body: str) -> tuple[float, float]:
    m_lim = re.search(r"\bCameraViewAngleLimits\s*=\s*\{([^}]*)\}", seat_body)
    if m_lim:
        vals = _parse_float_tuple(m_lim.group(1), 2)
        if vals is not None and 0.0 < vals[0] < vals[1] < 180.0:
            return (vals[0], vals[1])
    return _DEFAULT_FOV_LIMITS


def _read_user_fov_override(
    saved_games_dir: Path | None,
    aircraft: str,
    seat: str,
) -> float | None:
    if saved_games_dir is None:
        return None
    snap_fov = _read_user_snapview_fov(
        saved_games_dir / "Config" / "View" / "SnapViews.lua", aircraft, seat
    )
    if snap_fov is not None:
        return snap_fov
    return _read_options_default_fov(saved_games_dir / "Config" / "options.lua")


def _read_user_snapview_fov(snapviews_path: Path, aircraft: str, seat: str) -> float | None:
    if not snapviews_path.is_file():
        return None
    try:
        clean = _strip_lua_comments(snapviews_path.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return None
    keys = [f"{aircraft}_RIO", aircraft] if seat == "rio" else [aircraft]
    for key in keys:
        m_ac = re.search(rf'\[\s*"{re.escape(key)}"\s*\]\s*=\s*\{{', clean)
        if not m_ac:
            continue
        ac_body, _ = _extract_balanced(clean, m_ac.end() - 1, "{", "}")
        m_13 = re.search(r"\[\s*13\s*\]\s*=\s*\{", ac_body)
        if not m_13:
            continue
        slot_body, _ = _extract_balanced(ac_body, m_13.end() - 1, "{", "}")
        m_va = re.search(
            r'\["viewAngle"\]\s*=\s*(\d+(?:\.\d+)?)|\bviewAngle\s*=\s*(\d+(?:\.\d+)?)', slot_body
        )
        if m_va:
            raw = m_va.group(1) or m_va.group(2)
            fov = float(raw)
            if 0.0 < fov < 180.0:
                return fov
    return None


def _read_options_default_fov(options_path: Path) -> float | None:
    if not options_path.is_file():
        return None
    try:
        clean = _strip_lua_comments(options_path.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return None
    m_fov = re.search(r'\["defaultFOV"\]\s*=\s*(\d+(?:\.\d+)?)', clean)
    if m_fov:
        fov = float(m_fov.group(1))
        if 0.0 < fov < 180.0:
            return fov
    return None


def _resolve_module_paths(
    dcs_install_dir: Path,
    aircraft: str,
) -> tuple[Path, Path, Path | None, Path | None] | None:
    aircraft_root = dcs_install_dir / "Mods" / "aircraft"
    if not aircraft_root.is_dir():
        return None
    mod_dir, edm_hints = _find_mod_dir(aircraft_root, aircraft)
    if mod_dir is None:
        return None
    edm_path = _find_cockpit_edm(mod_dir, edm_hints)
    clickable_path = _find_first_file(
        mod_dir, ("Cockpit/Scripts/clickabledata.lua", "Cockpit/clickabledata.lua")
    )
    if edm_path is None or clickable_path is None:
        return None
    devices_path = _find_first_file(mod_dir, ("Cockpit/Scripts/devices.lua", "Cockpit/devices.lua"))
    views_path = _find_views_file(aircraft_root, mod_dir)
    return (edm_path, clickable_path, devices_path, views_path)


def _find_mod_dir(aircraft_root: Path, aircraft: str) -> tuple[Path | None, tuple[str, ...]]:
    known = _AIRCRAFT_MODULE_MAP.get(aircraft)
    if known is not None:
        candidate = aircraft_root / known[0]
        if candidate.is_dir():
            return (candidate, known[1])
    norm_target = re.sub(r"[^a-z0-9]", "", aircraft.lower())
    for child in sorted(aircraft_root.iterdir(), key=lambda p: p.name.casefold()):
        if not child.is_dir():
            continue
        norm_child = re.sub(r"[^a-z0-9]", "", child.name.lower())
        if norm_child and (norm_target == norm_child or norm_target.startswith(norm_child)):
            return (child, ())
    return (None, ())


def _find_cockpit_edm(mod_dir: Path, hints: tuple[str, ...]) -> Path | None:
    for rel in hints:
        candidate = mod_dir / rel
        if candidate.is_file():
            return candidate
    for search_dir in (mod_dir / "Cockpit" / "Shape", mod_dir / "Shapes", mod_dir / "Cockpit"):
        if not search_dir.is_dir():
            continue
        edms = sorted(
            (p for p in search_dir.iterdir() if p.is_file() and p.suffix.lower() == ".edm"),
            key=lambda p: ("cockpit" not in p.name.lower(), p.name.casefold()),
        )
        if edms:
            return edms[0]
    return None


def _find_first_file(mod_dir: Path, rels: tuple[str, ...]) -> Path | None:
    for rel in rels:
        candidate = mod_dir / rel
        if candidate.is_file():
            return candidate
    return None


def _find_views_file(aircraft_root: Path, mod_dir: Path) -> Path | None:
    direct = _find_first_file(mod_dir, ("Views.lua", "Entry/Views.lua"))
    if direct is not None:
        return direct
    fallback_name = _FALLBACK_VIEWS_MOD.get(mod_dir.name)
    if fallback_name is not None:
        return _find_first_file(aircraft_root / fallback_name, ("Views.lua", "Entry/Views.lua"))
    return None


def _cache_file_path(cache_dir: Path | None, aircraft: str, seat: str) -> Path:
    base = local_data_dir("cockpit_geom") if cache_dir is None else cache_dir
    safe_ac = re.sub(r"[^A-Za-z0-9_.-]+", "_", aircraft).strip("_") or "unknown"
    safe_seat = re.sub(r"[^A-Za-z0-9_.-]+", "_", seat).strip("_") or "pilot"
    return base / f"{safe_ac}__{safe_seat}.json"


def _load_cached_geometry(
    cache_path: Path,
    edm_mtime: int,
    clickable_mtime: int,
    fov_override: float | None,
) -> CockpitGeometryMap | None:
    if not cache_path.is_file():
        return None
    try:
        payload: Any = json.loads(cache_path.read_text(encoding="utf-8"))
        if (
            not isinstance(payload, dict)
            or payload.get("edm_mtime") != edm_mtime
            or payload.get("clickable_mtime") != clickable_mtime
            or payload.get("fov_override") != fov_override
        ):
            return None
        raw_geom = payload.get("geometry")
        if not isinstance(raw_geom, dict):
            return None
        return CockpitGeometryMap.model_validate_json(json.dumps(raw_geom))
    except (OSError, ValueError):
        return None


def _save_cached_geometry(
    cache_path: Path,
    edm_mtime: int,
    clickable_mtime: int,
    fov_override: float | None,
    geometry: CockpitGeometryMap,
) -> None:
    payload = {
        "edm_mtime": edm_mtime,
        "clickable_mtime": clickable_mtime,
        "fov_override": fov_override,
        "geometry": geometry.model_dump(mode="json"),
    }
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    except OSError:
        return


def load_cockpit_geometry(
    dcs_install_dir: Path,
    aircraft: str,
    *,
    cache_dir: Path | None = None,
    seat: str = "pilot",
    saved_games_dir: Path | None = None,
) -> CockpitGeometryMap | None:
    """Resolve, parse, cache, and return cockpit switch geometry for ``aircraft`` and ``seat``."""
    resolved = _resolve_module_paths(dcs_install_dir, aircraft)
    if resolved is None:
        return None
    edm_path, clickable_path, devices_path, views_path = resolved
    edm_mtime = edm_path.stat().st_mtime_ns
    clickable_mtime = clickable_path.stat().st_mtime_ns
    fov_override = _read_user_fov_override(saved_games_dir, aircraft, seat)
    cache_path = _cache_file_path(cache_dir, aircraft, seat)
    cached = _load_cached_geometry(cache_path, edm_mtime, clickable_mtime, fov_override)
    if cached is not None:
        return cached
    connectors = parse_edm_connectors(edm_path)
    clickable, seat_access = _parse_clickable_entries_with_seats(clickable_path, devices_path)
    views = parse_views_metadata(views_path) if views_path is not None else {}
    pilot_meta = views.get("pilot", (_DEFAULT_EYE_XYZ, _DEFAULT_FOV_DEG, _DEFAULT_FOV_LIMITS))
    seat_meta = views.get(seat, pilot_meta)
    eye_xyz, view_fov, fov_limits = seat_meta
    pilot_eye = pilot_meta[0]
    shift = (pilot_eye[0] - eye_xyz[0], pilot_eye[1] - eye_xyz[1], pilot_eye[2] - eye_xyz[2])
    switches = _join_switches(connectors, clickable, seat_access, seat, shift)
    geometry = CockpitGeometryMap(
        aircraft=aircraft,
        seat=seat,
        cockpit_eye_xyz=eye_xyz,
        default_fov_deg=fov_override if fov_override is not None else view_fov,
        fov_limits=fov_limits,
        switches=switches,
    )
    _save_cached_geometry(cache_path, edm_mtime, clickable_mtime, fov_override, geometry)
    return geometry


def _join_switches(
    connectors: dict[str, tuple[float, float, float]],
    clickable: dict[str, tuple[int, int, str, SwitchKind]],
    seat_access: dict[str, frozenset[str]],
    seat: str,
    shift: tuple[float, float, float],
) -> tuple[CockpitSwitchEntry, ...]:
    out: list[CockpitSwitchEntry] = []
    for elem, (dev_id, cmd_id, hint, kind) in clickable.items():
        xyz = connectors.get(elem)
        if xyz is None:
            continue
        allowed = seat_access.get(elem)
        if allowed is not None and seat not in allowed:
            continue
        out.append(
            CockpitSwitchEntry(
                connector=elem,
                device_id=dev_id,
                command_id=cmd_id,
                hint=hint,
                kind=kind,
                cx=xyz[0] + shift[0],
                cy=xyz[1] + shift[1],
                cz=xyz[2] + shift[2],
            )
        )
    return tuple(out)


def detect_active_seat(
    eye_local: tuple[float, float, float],
    seat_eyes: dict[str, tuple[float, float, float]],
) -> str:
    """Return the seat name whose nominal ``CockpitLocalPoint`` is closest to ``eye_local``."""
    if not seat_eyes:
        return "pilot"
    return min(
        seat_eyes,
        key=lambda name: math.hypot(
            eye_local[0] - seat_eyes[name][0],
            eye_local[1] - seat_eyes[name][1],
            eye_local[2] - seat_eyes[name][2],
        ),
    )
