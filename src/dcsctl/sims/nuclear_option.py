# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional modular Nuclear Option simulator plugin and stateful Auto-CMS planner."""

from __future__ import annotations

import json
import math
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_paths
from dcsctl.core.assists import CmsActionKind, FlightContext, SimId, ThreatState
from dcsctl.core.control_index import ControlEntry, format_combo, search_entries
from dcsctl.core.models import StrictModel
from dcsctl.core.semantic_guard import evaluate_repeat_guard, is_destructive_request
from dcsctl.sims import (
    SIM_INSTALL_SPECS,
    _win32_input,
    discover_sim_install,
    guard_singleplayer_unpaused,
    strip_sim_prefix,
)


class NuclearOptionBinding(StrictModel):
    """Single keyboard binding for a Nuclear Option Rewired action."""

    action_id: int
    name: str
    key: str
    modifiers: tuple[str, ...] = ()
    destructive: bool = False

    def combo(self) -> str:
        """Format modifiers and key into a concise keyboard binding string."""
        return format_combo(self.key, self.modifiers)


KeySender = Callable[[NuclearOptionBinding], None]

DEFAULT_BINDINGS: tuple[NuclearOptionBinding, ...] = (
    NuclearOptionBinding(action_id=12, name="Countermeasures", key="X"),
    NuclearOptionBinding(action_id=10, name="Next Countermeasure", key="V"),
    NuclearOptionBinding(action_id=5, name="Fire", key="Space"),
    NuclearOptionBinding(action_id=9, name="Next Weapon", key="Tab"),
    NuclearOptionBinding(action_id=51, name="Previous Weapon", key="["),
    NuclearOptionBinding(action_id=11, name="Gear", key="G"),
    NuclearOptionBinding(action_id=6, name="Brake", key="B"),
    NuclearOptionBinding(action_id=14, name="Flight Assist", key="F"),
    NuclearOptionBinding(action_id=13, name="Night Vis", key="N"),
    NuclearOptionBinding(action_id=15, name="Radar", key="R"),
    NuclearOptionBinding(action_id=50, name="Toggle Engine", key="I", destructive=True),
    NuclearOptionBinding(action_id=49, name="Nav Lights", key="O"),
    NuclearOptionBinding(action_id=52, name="Link Guns", key="U"),
    NuclearOptionBinding(action_id=54, name="Turret Control", key="H"),
    NuclearOptionBinding(action_id=43, name="Radial Menu", key="J"),
    NuclearOptionBinding(action_id=53, name="Weapon Wheel", key="K"),
    NuclearOptionBinding(action_id=7, name="Select", key="Enter"),
    NuclearOptionBinding(action_id=8, name="Cancel", key="Backspace"),
    NuclearOptionBinding(
        action_id=16,
        name="Eject",
        key="E",
        modifiers=("Ctrl", "Shift"),
        destructive=True,
    ),
)

_DEFAULT_BY_ACTION_ID: dict[int, NuclearOptionBinding] = {b.action_id: b for b in DEFAULT_BINDINGS}

_ACTION_CATEGORIES: dict[int, str] = {
    12: "Countermeasures Flares Chaff Jammer Dispense",
    10: "Countermeasures Cycle Next Station",
    5: "Weapons Fire Trigger",
    9: "Weapons Select Guns Missiles Cycle",
    51: "Weapons Previous Cycle",
    52: "Weapons Guns Cannon Link Select",
    54: "Weapons Turret Control",
    11: "Flight Controls Landing Gear",
    6: "Flight Controls Airbrake Speedbrake Boards",
    14: "Flight Controls Flight Assist Hover",
    13: "Sensors Night Vision NVG",
    15: "Sensors Radar Toggle",
    50: "Systems Engine Ignition",
    49: "Systems Exterior Navigation Lights",
    43: "UI Radial Menu",
    53: "UI Weapon Wheel",
    7: "Sensors Target Lock Acquire Select",
    8: "Sensors Target Deselect Unlock Break Clear",
    16: "Safety Eject",
}

DEFAULT_INSTALL_CANDIDATES: tuple[Path, ...] = tuple(
    Path(cand) for cand, _ in SIM_INSTALL_SPECS["nuclear_option"]
)
_INSTALL_MARKER: str = SIM_INSTALL_SPECS["nuclear_option"][0][1]

_UNITY_KEYCODE_NAMES: dict[int, str] = {
    8: "Backspace",
    9: "Tab",
    13: "Enter",
    27: "Escape",
    32: "Space",
    39: "'",
    44: ",",
    45: "-",
    46: ".",
    47: "/",
    **{code: chr(code) for code in range(48, 58)},
    59: ";",
    61: "=",
    91: "[",
    92: "\\",
    93: "]",
    96: "`",
    **{code: chr(code).upper() for code in range(97, 123)},
    127: "Delete",
    273: "Up",
    274: "Down",
    275: "Right",
    276: "Left",
    277: "Insert",
    278: "Home",
    279: "End",
    280: "PageUp",
    281: "PageDown",
    **{281 + n: f"F{n}" for n in range(1, 13)},
}

_REWIRED_MODIFIERS: dict[int, str] = {
    1: "Ctrl",
    2: "Alt",
    3: "Shift",
    4: "Win",
}

_KEY_TO_VK: dict[str, int] = {
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Shift": 0x10,
    "Ctrl": 0x11,
    "Alt": 0x12,
    "Escape": 0x1B,
    "Space": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "Left": 0x25,
    "Up": 0x26,
    "Right": 0x27,
    "Down": 0x28,
    "Insert": 0x2D,
    "Delete": 0x2E,
    **{str(n): 0x30 + n for n in range(10)},
    **{chr(code): code for code in range(0x41, 0x5B)},
    "Win": 0x5B,
    **{f"F{n}": 0x6F + n for n in range(1, 13)},
    ";": 0xBA,
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}

_EXTENDED_KEYS = frozenset(
    {"Up", "Down", "Left", "Right", "Insert", "Delete", "Home", "End", "PageUp", "PageDown", "Win"}
)

_RADAR_SEEKERS = frozenset({"ARH", "SARH", "ARAD"})
_REWIRED_REG_PATH = r"Software\Shockfront\NuclearOption"
_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)
_UNSAFE_XML_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def default_telemetry_path() -> Path:
    """Return the default BepInEx single-player telemetry JSON path."""
    return dcs_paths.local_data_dir("nuclear_option", "telemetry.json")


def _child_text(elem: ET.Element, tag: str) -> str:
    for child in elem:
        if child.tag.rsplit("}", 1)[-1] == tag and child.text is not None:
            return child.text.strip()
    return ""


def _parse_int_text(raw: str) -> int | None:
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_action_element(elem: ET.Element) -> NuclearOptionBinding | None:
    if _child_text(elem, "enabled").lower() == "false":
        return None
    action_id = _parse_int_text(_child_text(elem, "actionId"))
    if action_id is None or action_id not in _DEFAULT_BY_ACTION_ID:
        return None
    key_code = _parse_int_text(_child_text(elem, "keyboardKeyCode"))
    key_name = _UNITY_KEYCODE_NAMES.get(key_code) if key_code is not None else None
    if key_name is None:
        return None
    modifiers: list[str] = []
    for mod_tag in ("modifierKey1", "modifierKey2", "modifierKey3"):
        mod_code = _parse_int_text(_child_text(elem, mod_tag))
        mod_name = _REWIRED_MODIFIERS.get(mod_code) if mod_code is not None else None
        if mod_name and mod_name not in modifiers:
            modifiers.append(mod_name)
    template = _DEFAULT_BY_ACTION_ID[action_id]
    return NuclearOptionBinding(
        action_id=template.action_id,
        name=template.name,
        key=key_name,
        modifiers=tuple(modifiers),
        destructive=template.destructive,
    )


def _parse_rewired_root(xml_text: str) -> ET.Element | None:
    cleaned = xml_text.strip().lstrip("\ufeff")
    if not cleaned or _UNSAFE_XML_RE.search(cleaned):
        return None
    cleaned = _XML_DECL_RE.sub("", cleaned, count=1).strip()
    try:
        return ET.fromstring(cleaned)  # noqa: S314
    except ET.ParseError:
        return None


def parse_rewired_xml(xml_text: str) -> dict[str, NuclearOptionBinding]:
    """Safely parse Rewired KeyboardMap XML into known Nuclear Option action bindings."""
    root = _parse_rewired_root(xml_text)
    if root is None:
        return {}
    result: dict[str, NuclearOptionBinding] = {}
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "ActionElementMap":
            continue
        binding = _parse_action_element(elem)
        if binding is not None and binding.name not in result:
            result[binding.name] = binding
    return result


def _disabled_rewired_actions(xml_text: str) -> set[str]:
    root = _parse_rewired_root(xml_text)
    if root is None:
        return set()
    disabled: set[str] = set()
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "ActionElementMap":
            continue
        action_id = _parse_int_text(_child_text(elem, "actionId"))
        if action_id is None or action_id not in _DEFAULT_BY_ACTION_ID:
            continue
        if _parse_action_element(elem) is None:
            disabled.add(_DEFAULT_BY_ACTION_ID[action_id].name)
    return disabled


def _read_registry_keyboard_xmls() -> tuple[
    str, ...
]:  # pragma: no cover - live Win32 registry OS boundary
    xmls: list[str] = []
    if sys.platform == "win32":
        import winreg  # noqa: PLC0415

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REWIRED_REG_PATH) as key:
                index = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    if "dataType=ControllerMap|" not in name:
                        continue
                    if "controllerMapType=KeyboardMap" not in name:
                        continue
                    if isinstance(value, bytes):
                        text = value.decode("utf-8", errors="ignore").rstrip("\x00")
                    elif isinstance(value, str):
                        text = value
                    else:
                        continue
                    if text:
                        xmls.append(text)
        except OSError:
            return ()
    return tuple(xmls)


def load_bindings(
    xml_sources: tuple[str, ...] | list[str] | None = None,
) -> dict[str, NuclearOptionBinding]:
    """Load Nuclear Option bindings from Rewired registry XML, falling back to verified defaults."""
    bindings: dict[str, NuclearOptionBinding] = {b.name: b for b in DEFAULT_BINDINGS}
    sources = _read_registry_keyboard_xmls() if xml_sources is None else xml_sources
    enabled_in_any: dict[str, NuclearOptionBinding] = {}
    disabled_all: set[str] = set()
    for xml_text in sources:
        enabled_in_any.update(parse_rewired_xml(xml_text))
        disabled_all.update(_disabled_rewired_actions(xml_text))
    for disabled_name in disabled_all - set(enabled_in_any):
        bindings.pop(disabled_name, None)
    bindings.update(enabled_in_any)
    return bindings


def _as_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_opt_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _as_opt_float(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        val = float(value)
        return val if math.isfinite(val) else None
    return None


def _as_opt_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    return None


def _normalize_cm_station(raw: str) -> str:
    low = raw.strip().lower()
    if "flare" in low:
        return "flares"
    if "jam" in low:
        return "jammer"
    if "chaff" in low:
        return "chaff"
    return low


def _parse_seekers(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(item.strip().upper() for item in raw if isinstance(item, str) and item.strip())


def parse_telemetry_json(payload: dict[str, Any]) -> tuple[FlightContext, ThreatState]:
    """Parse BepInEx single-player JSON telemetry into normalized FlightContext and ThreatState."""
    ias_kt = _as_opt_float(payload.get("ias_kt"))
    altitude_agl_ft = _as_opt_float(payload.get("altitude_agl_ft"))
    raw_heading = _as_opt_float(payload.get("heading_deg"))
    heading_deg = raw_heading % 360.0 if raw_heading is not None else None
    airborne_raw = _as_opt_bool(payload.get("airborne"))
    airborne = (
        airborne_raw
        if airborne_raw is not None
        else (altitude_agl_ft is not None and altitude_agl_ft >= 15.0)
    )
    flare_count = _as_opt_int(payload.get("flare_count"))
    chaff_count = _as_opt_int(payload.get("chaff_count"))
    seekers = _parse_seekers(payload.get("incoming_seekers"))
    ir_threat = "IR" in seekers or (_as_opt_bool(payload.get("ir_threat")) is True)
    missile_launch = bool(seekers) or (_as_opt_bool(payload.get("missile_launch")) is True)
    radar_lock = any(seeker in _RADAR_SEEKERS for seeker in seekers) or (
        _as_opt_bool(payload.get("radar_lock")) is True
    )
    raw_bearing = _as_opt_float(payload.get("threat_bearing_deg"))
    bearing_deg = raw_bearing % 360.0 if raw_bearing is not None else None
    emitters_raw = _as_opt_int(payload.get("emitters"))
    emitters = max(0, emitters_raw) if emitters_raw is not None else 0
    active_station = _normalize_cm_station(_as_str(payload.get("active_cm")))
    context = FlightContext(
        sim="nuclear_option",
        aircraft=_as_str(payload.get("aircraft")),
        session=_as_str(payload.get("session")),
        airborne=airborne,
        paused=_as_opt_bool(payload.get("paused")) is not False,
        multiplayer=_as_opt_bool(payload.get("multiplayer")) is not False,
        ias_kt=ias_kt,
        altitude_agl_ft=altitude_agl_ft,
        heading_deg=heading_deg,
        gear_down=_as_opt_bool(payload.get("gear_down")),
        gun_rounds=_as_opt_int(payload.get("gun_rounds")),
        missiles=_as_opt_int(payload.get("missiles")),
        stores=_as_str(payload.get("stores")),
        chaff=chaff_count,
        flare=flare_count,
    )
    threat = ThreatState(
        radar_lock=radar_lock,
        missile_launch=missile_launch,
        ir_threat=ir_threat,
        bearing_deg=bearing_deg,
        bearing_frame="compass",
        emitters=emitters,
        chaff_count=chaff_count,
        flare_count=flare_count,
        active_station=active_station,
    )
    return context, threat


def read_telemetry_file(
    path: Path,
    now: float | None = None,
    max_age_s: float = 3.0,
) -> tuple[FlightContext, ThreatState] | None:
    """Read and validate a fresh Nuclear Option telemetry JSON file, or None if missing/stale."""
    try:
        stat = path.stat()
    except OSError:
        return None
    current = time.time() if now is None else now
    if current - stat.st_mtime > max_age_s:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    ts = _as_opt_float(data.get("timestamp"))
    if ts is not None and current - ts > max_age_s:
        return None
    return parse_telemetry_json(data)


def plan_nuclear_option_cms(action: CmsActionKind, threat: ThreatState) -> tuple[str, ...]:
    """Plan Nuclear Option stateful CMS key sequence for a decided Auto-CMS action."""
    if action == "none":
        return ()
    station = _normalize_cm_station(threat.active_station)
    if action == "chaff" and threat.chaff_count == 0 and station != "jammer":
        return ()
    needs_cycle = False
    if station:
        if action == "flare":
            needs_cycle = station != "flares"
        elif action == "chaff":
            needs_cycle = station not in {"jammer", "chaff"}
        elif (threat.ir_threat and station == "jammer") or (
            threat.radar_lock and not threat.ir_threat and station == "flares"
        ):
            needs_cycle = True
    if needs_cycle:
        return ("Next Countermeasure", "Countermeasures")
    return ("Countermeasures",)


def _is_process_running(image_name: str) -> bool:
    return _win32_input.is_process_running(image_name)


def _is_foreground_process(image_name: str) -> bool:
    return _win32_input.is_foreground_process(image_name)


def _send_binding_win32(binding: NuclearOptionBinding) -> None:
    vks: list[tuple[int, bool]] = []
    for key_name in (*binding.modifiers, binding.key):
        vk = _KEY_TO_VK.get(key_name)
        if vk is None:
            raise ValueError(f"Unsupported Win32 key name: {key_name!r}")
        vks.append((vk, key_name in _EXTENDED_KEYS))
    _win32_input.send_vk_chord(
        "NuclearOption.exe",
        vks,
        is_foreground=_is_foreground_process,
    )


class NuclearOptionPlugin:
    """Optional modular SimPlugin adapter for Nuclear Option."""

    sim_id: SimId = "nuclear_option"
    display_name: str = "Nuclear Option"

    def __init__(
        self,
        telemetry_path: Path | None = None,
        install_candidates: tuple[Path, ...] | None = None,
        bindings: dict[str, NuclearOptionBinding] | None = None,
        send_key: KeySender | None = None,
    ) -> None:
        self._telemetry_path = (
            default_telemetry_path() if telemetry_path is None else telemetry_path
        )
        self._install_candidates: tuple[Path, ...] | None = install_candidates
        self._bindings: dict[str, NuclearOptionBinding] | None = (
            None if bindings is None else dict(bindings)
        )
        self._send_key: KeySender = _send_binding_win32 if send_key is None else send_key

    def _get_bindings(self) -> dict[str, NuclearOptionBinding]:
        if self._bindings is None:
            self._bindings = load_bindings()
        return self._bindings

    def detect_install(self) -> Path | None:
        """Return the first detected Nuclear Option installation directory, or None."""
        return discover_sim_install("nuclear_option", search_dirs=self._install_candidates)

    def is_running(self) -> bool:
        """Return True if NuclearOption.exe is currently running."""
        return _is_process_running("NuclearOption.exe")

    def read_state(
        self,
        now: float | None = None,
        max_age_s: float = 3.0,
    ) -> tuple[FlightContext, ThreatState] | None:
        """Read the latest fresh single-player telemetry snapshot, or None if unavailable."""
        return read_telemetry_file(self._telemetry_path, now=now, max_age_s=max_age_s)

    def _control_entries(self, *, allow_destructive: bool = False) -> tuple[ControlEntry, ...]:
        entries: list[ControlEntry] = []
        for binding in self._get_bindings().values():
            combo = binding.combo()
            is_destructive = binding.destructive or bool(is_destructive_request("", binding.name))
            blocked = is_destructive and not allow_destructive
            entries.append(
                ControlEntry(
                    control_id=f"nuclear_option:{'_'.join(binding.name.lower().split())}",
                    aircraft=self.display_name,
                    source="rewired",
                    identifier=f"action_{binding.action_id}",
                    interface="keybind",
                    label=binding.name,
                    category=_ACTION_CATEGORIES.get(binding.action_id, "General"),
                    bindings=(combo,) if combo else (),
                    value_hint="destructive (blocked)" if blocked else "",
                    unavailable=(
                        "guarded action blocked "
                        "(repeat call required, or switch Guard: Eager in Settings)"
                        if blocked
                        else ""
                    ),
                )
            )
        return tuple(entries)

    def list_controls(
        self, query: str = "", limit: int = 25, *, allow_destructive: bool = False
    ) -> list[ControlEntry]:
        """List and rank Nuclear Option keyboard controls matching a query."""
        return search_entries(
            self._control_entries(allow_destructive=allow_destructive), query, limit=limit
        )

    def _find_binding(self, name: str) -> NuclearOptionBinding | None:
        raw = strip_sim_prefix(name, "nuclear_option")
        needle = " ".join(raw.replace("_", " ").lower().split())
        for binding in self._get_bindings().values():
            if binding.name.lower() == needle or str(binding.action_id) == needle:
                return binding
        return None

    def _guard_not_multiplayer(self) -> None:
        guard_singleplayer_unpaused(self.read_state(), self.display_name)

    def execute_control(self, name: str, *, allow_destructive: bool = False) -> str:
        """Send one Nuclear Option control; refuse destructive actions unless allow_destructive."""
        self._guard_not_multiplayer()
        binding = self._find_binding(name)
        if binding is None:
            if not allow_destructive and is_destructive_request(name):
                return f"Refused destructive control request: {name!r}."
            return f"Unknown Nuclear Option control: {name!r}."
        if not allow_destructive and (
            binding.destructive
            or is_destructive_request(name, binding.name)
            or evaluate_repeat_guard("", binding.name)[0] != "none"
        ):
            return f"Refused destructive control '{binding.name}' ({binding.combo()})."
        self._send_key(binding)
        return f"Sent '{binding.name}' ({binding.combo()})."

    def dispense_cms(self, action: CmsActionKind, threat: ThreatState) -> str:
        """Plan and dispatch stateful Nuclear Option countermeasures for an Auto-CMS decision."""
        self._guard_not_multiplayer()
        steps = plan_nuclear_option_cms(action, threat)
        if not steps:
            return "No countermeasures dispensed."
        resolved: list[NuclearOptionBinding] = []
        for step in steps:
            binding = self._find_binding(step)
            if binding is None:
                raise ValueError(f"Missing required Nuclear Option CMS binding: {step!r}.")
            resolved.append(binding)
        outcomes: list[str] = []
        for binding in resolved:
            self._send_key(binding)
            outcomes.append(f"Sent '{binding.name}' ({binding.combo()}).")
        return " ".join(outcomes)
