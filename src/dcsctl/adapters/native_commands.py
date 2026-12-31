# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolved FC3 bindings and installed Heatblur proxy commands; never arbitrary Lua."""

import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dcsctl.adapters.actions import _action_lock, live_session
from dcsctl.adapters.dcs_runtime import bridge_status, find_install, send_request
from dcsctl.core.aircraft_modules import F14, FC3, SUPPORTED
from dcsctl.core.errors import InvalidInputError

__all__ = ["F14", "FC3", "SUPPORTED"]


@dataclass(frozen=True)
class Binding:
    identifier: str
    description: str
    category: str
    unavailable: str = ""
    combos: str = ""


def catalogue(dcs_dir: Path, aircraft: str, *, refresh: bool = False) -> list[Binding]:
    if aircraft not in SUPPORTED:
        raise InvalidInputError(
            "Native catalogue requires FC3, P-51D/TF-51D, F-14, FA-18C, F-16C, A-4E-C or F-22A."
        )
    path = dcs_dir / "dcsctl" / f"catalog-{aircraft}.tsv"
    session = bridge_status(dcs_dir).get("session", "")
    if refresh or not path.exists():
        with _action_lock(dcs_dir, wait_s=1.8):
            sequence = send_request(dcs_dir, f"catalog {aircraft}", expected_session=session)
            _wait(dcs_dir, session, sequence, f"catalog {aircraft} ready", threading.Event())
    data = path.read_text(encoding="utf-8")
    if len(data) > 2_000_000:
        raise InvalidInputError("Native catalogue exceeds size limit.")
    lines = data.splitlines()
    if not lines or lines[0] != f"1\t{session}\t{aircraft}":
        if not refresh:
            return catalogue(dcs_dir, aircraft, refresh=True)
        raise InvalidInputError("Native catalogue session mismatch.")
    result = []
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) not in (4, 5) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", fields[0]):
            raise InvalidInputError("Malformed native catalogue row.")
        result.append(Binding(*fields))
    if not result:
        raise InvalidInputError("Native catalogue is empty.")
    return result


def _wait(dcs_dir: Path, session: str, sequence: int, prefix: str, stop: threading.Event) -> str:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if stop.wait(0.1):
            return "Cancelled after sending; outcome unverified. No automatic retry."
        state = bridge_status(dcs_dir)
        if not state:
            continue
        if state.get("session") != session:
            raise InvalidInputError("Session changed; outcome unverified. No automatic retry.")
        if state.get("request_seq") != str(sequence):
            continue
        last = state.get("last", "")
        if last.startswith(prefix):
            return last
        if "pending release" not in last:
            raise InvalidInputError(f"Hook did not accept command: {last}")
    raise InvalidInputError("Hook acknowledgement timed out; no automatic retry.")


def execute(  # noqa: PLR0913 - explicit session and authorization boundary
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set():
        raise InvalidInputError("Native commands are disabled or cancelled.")
    binding = next((b for b in catalogue(dcs_dir, aircraft) if b.identifier == identifier), None)
    if binding is None or binding.unavailable or identifier.startswith("axis_"):
        raise InvalidInputError(binding.unavailable if binding else "Unknown native binding.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if live_session(dcs_dir, aircraft) != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before command.")
        sequence = send_request(dcs_dir, f"bind {identifier}", expected_session=expected_session)
        acknowledgement = _wait(
            dcs_dir, expected_session, sequence, f"bind {identifier} sent", stop
        )
    if acknowledgement.startswith("Cancelled"):
        return acknowledgement
    status = "sent and released" if acknowledgement.endswith("sent and released") else "sent"
    return f"{binding.description}: {status}. Aircraft effect unverified; no retry."


def execute_axis(  # noqa: PLR0913, PLR0917 - explicit authorization and session boundary
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    value: float,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set() or not math.isfinite(value) or not -1 <= value <= 1:
        raise InvalidInputError("Axis commands need opt-in and a finite value between -1 and 1.")
    binding = next((b for b in catalogue(dcs_dir, aircraft) if b.identifier == identifier), None)
    if binding is None or binding.unavailable or not identifier.startswith("axis_"):
        raise InvalidInputError("Unknown or unavailable axis.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if live_session(dcs_dir, aircraft) != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before axis command.")
        wire = f"axis {identifier}_{value:.6f}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        acknowledgement = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if acknowledgement.startswith("Cancelled"):
        return acknowledgement
    return (
        f"{binding.description}: sent value {value:g}; effect unverified. "
        "No automatic return to neutral; another input must change it."
    )


def jester_catalogue(aircraft: str, install: Path | None = None) -> list[Binding]:
    if aircraft not in F14:
        raise InvalidInputError("Jester requires an F-14 variant.")
    root = install or Path(find_install().path)
    source = (root / "Mods/aircraft/F14/Cockpit/command_defs.lua").read_text(encoding="utf-8")
    result = []
    for name, number in re.findall(r"\b(PROXY_[A-Za-z0-9_]+)\s*=\s*(100[0-9]{2})\s*,", source):
        n = int(number)
        if n in (10023, 10099) or not (10000 <= n <= 10047 or 10080 <= n <= 10088):
            continue
        if 10036 <= n <= 10047 and aircraft != "F-14BU":
            continue
        result.append(
            Binding(number, name.removeprefix("PROXY_").replace("_", " "), "Jester/Iceman")
        )
    return result


def execute_jester(  # noqa: PLR0913, PLR0917 - explicit session and authorization boundary
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    value: float,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set() or not math.isfinite(value) or not -1 <= value <= 1:
        raise InvalidInputError("Jester needs opt-in and a finite value between -1 and 1.")
    binding = next((b for b in jester_catalogue(aircraft) if b.identifier == identifier), None)
    if binding is None:
        raise InvalidInputError("Jester command is not in the installed catalogue.")
    # The only indefinite proxy action is BU IR lasing; require its bounded duration form.
    if identifier == "10047" and value < 0:
        raise InvalidInputError("Use a bounded lasing duration (0 to 1), not indefinite lasing.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if live_session(dcs_dir, aircraft) != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before command.")
        wire = f"jester {identifier}_{value:.6f}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        acknowledgement = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if acknowledgement.startswith("Cancelled"):
        return acknowledgement
    return f"{binding.description}: sent. Jester response and aircraft effect unverified; no retry."


def execute_view(  # noqa: PLR0913 - explicit session and authorization boundary
    dcs_dir: Path,
    command_id: int,
    label: str,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set():
        raise InvalidInputError("View commands are disabled or cancelled.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if bridge_status(dcs_dir).get("session") != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before view command.")
        wire = f"view {command_id}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        ack = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if ack.startswith("Cancelled"):
        return ack
    return f"{label}: sent."


def execute_radio_menu(
    dcs_dir: Path,
    command_ids: tuple[int, ...],
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set() or not command_ids:
        raise InvalidInputError("Radio commands require opt-in and at least one menu step.")
    payload = ",".join(str(cid) for cid in command_ids)
    with _action_lock(dcs_dir, wait_s=1.8):
        if bridge_status(dcs_dir).get("session") != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before radio command.")
        wire = f"radio {payload}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        ack = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if ack.startswith("Cancelled"):
        return ack
    return f"Radio menu sequence ({len(command_ids)} steps): sent."


def execute_tune_radio(  # noqa: PLR0913, PLR0917 - explicit radio device & safety boundary
    dcs_dir: Path,
    dev_id: int,
    freq_mhz: float,
    modulation: str,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    """Programmatically tune a DCS cockpit radio transceiver via dcsctl-hook.lua."""
    if not allow or stop.is_set():
        raise InvalidInputError("Radio tune commands are disabled or cancelled.")
    if not (1 <= dev_id <= 120) or not (1.0 <= freq_mhz <= 1500.0):
        raise InvalidInputError(f"Radio tune out of range: dev={dev_id}, freq={freq_mhz} MHz.")
    mod_code = 1 if modulation.strip().upper() == "FM" else 0
    freq_hz = round(freq_mhz * 1_000_000)
    with _action_lock(dcs_dir, wait_s=1.8):
        if bridge_status(dcs_dir).get("session") != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before radio tune.")
        wire = f"tune {dev_id},{freq_hz},{mod_code}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        ack = _wait(dcs_dir, expected_session, sequence, f"tune {dev_id} ", stop)
    if ack.startswith("Cancelled"):
        return ack
    return f"Tuned radio dev {dev_id} to {freq_mhz:.3f} MHz {'FM' if mod_code else 'AM'} ({ack})."


_AIRCRAFT_RADIO_PTT_BINDS: dict[str, tuple[tuple[int, str, str], ...]] = {
    "FA-18C_hornet": (
        (38, "COMM1", "COMM Switch - COMM 1 (call radio menu)"),
        (39, "COMM2", "COMM Switch - COMM 2 (call radio menu)"),
    ),
    "F-16C_50": (
        (36, "COM1 UHF", "Transmit Switch - UHF (call radio menu)"),
        (38, "COM2 VHF", "Transmit Switch - VHF (call radio menu)"),
    ),
    "F-14B": (
        (3, "UHF1", "Mic Button UHF1 (ARC-159)"),
        (4, "UHF2", "Mic Button UHF2 (ARC-182)"),
    ),
    "F-14A-135-GR": (
        (3, "UHF1", "Mic Button UHF1 (ARC-159)"),
        (4, "UHF2", "Mic Button UHF2 (ARC-182)"),
    ),
    "F-14BU": (
        (3, "UHF1", "Mic Button UHF1 (ARC-159)"),
        (4, "UHF2", "Mic Button UHF2 (ARC-182)"),
    ),
}


def _read_radio_transcript(dcs_dir: Path, session: str) -> list[str]:
    rpath = dcs_dir / "dcsctl" / "radio-messages.tsv"
    if not rpath.is_file():
        return []
    try:
        lines = [
            ln.strip()
            for ln in rpath.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
    except OSError:
        return []
    if lines and lines[0].startswith("1\t"):
        if session and lines[0].split("\t", 1)[1].strip() != session:
            return []
        lines = lines[1:]
    return lines


def _parse_mission_stations(status: dict[str, str]) -> list[tuple[str, str, float, str]]:
    stations: list[tuple[str, str, float, str]] = []
    for idx in range(1, 7):
        parts = status.get(f"flight.stations.{idx}", "").strip().split("|")
        if len(parts) < 4:
            continue
        try:
            fm = float(parts[2])
        except ValueError:
            continue
        stations.append(
            (parts[0].strip(), parts[1].strip().upper(), fm, parts[3].strip().upper() or "AM")
        )
    return stations


def _find_station_by_roles(
    stations: list[tuple[str, str, float, str]], roles: tuple[str, ...]
) -> tuple[float, str, str] | None:
    for role in roles:
        hit = next((s for s in stations if s[1] == role), None)
        if hit is not None:
            return (hit[2], hit[3], f"{hit[0]} ({hit[1]})")
    return None


def _pick_station_target(
    status: dict[str, str],
    steps: str,
    station: str,
    frequency_mhz: float | None,
) -> tuple[float, str, str] | None:
    if frequency_mhz is not None and 1.0 <= frequency_mhz <= 1500.0:
        fm_v = round(float(frequency_mhz), 3)
        mod_v = "FM" if 30.0 <= fm_v <= 88.0 else "AM"
        return (fm_v, mod_v, f"{fm_v:.3f} MHz")
    stations = _parse_mission_stations(status)
    if not stations:
        return None
    req = station.strip().lower()
    if req:
        role_map: dict[str, tuple[str, ...]] = {
            "carrier": ("CARRIER",),
            "airfield": ("AIRFIELD",),
            "awacs": ("AWACS",),
            "tanker": ("TANKER",),
            "atc": ("CARRIER", "AIRFIELD"),
        }
        direct = next(
            (
                (fm, mod, f"{nm} ({role})")
                for nm, role, fm, mod in stations
                if req in nm.lower() or req == role.lower()
            ),
            None,
        )
        roles = role_map.get(req, ())
        if direct is not None or roles:
            return direct or _find_station_by_roles(stations, roles)
    st_low = steps.strip().lower()
    for prefix, roles in (
        ("tanker", ("TANKER",)),
        ("awacs", ("AWACS",)),
        ("atc", ("CARRIER", "AIRFIELD")),
    ):
        if st_low.startswith(prefix):
            return _find_station_by_roles(stations, roles)
    return None


def _read_live_radio_freqs(status: dict[str, str]) -> dict[int, tuple[float, str, bool]]:
    live_freqs: dict[int, tuple[float, str, bool]] = {}
    for idx in range(1, 5):
        parts = status.get(f"flight.radios.{idx}", "").strip().split("|")
        if len(parts) < 4:
            continue
        try:
            did, fm = int(parts[0]), float(parts[1])
        except ValueError:
            continue
        mod = parts[2].strip().upper() or "AM"
        live_freqs[did] = (fm, mod, parts[3].strip().lower() in ("true", "1", "on"))
    return live_freqs


def _freq_matches(
    cur: tuple[float, str, bool] | None, target_freq: float | None, target_mod: str = "AM"
) -> bool:
    return bool(
        target_freq is not None
        and cur is not None
        and cur[2]
        and abs(cur[0] - target_freq) <= 0.015
        and cur[1] == target_mod
    )


def _select_radio_slot(
    aircraft: str,
    status: dict[str, str],
    target_freq: float | None,
    radio_hint: str,
    target_mod: str = "AM",
) -> tuple[int | None, str, str, bool]:
    """Return (dev_id, radio_label, ptt_bind_label, already_tuned)."""
    slots = _AIRCRAFT_RADIO_PTT_BINDS.get(aircraft, ())
    live_freqs = _read_live_radio_freqs(status)
    rh = radio_hint.strip().lower().replace(" ", "")
    if slots:
        slot_idx = (
            1
            if rh in ("comm2", "com2", "vhf", "uhf2", "radio2", "2") and len(slots) >= 2
            else (0 if rh in ("comm1", "com1", "uhf", "uhf1", "radio1", "1") else None)
        )
        if slot_idx is not None:
            did, lbl, bind = slots[slot_idx]
            return (did, lbl, bind, _freq_matches(live_freqs.get(did), target_freq, target_mod))
        for did, lbl, bind in slots:
            if _freq_matches(live_freqs.get(did), target_freq, target_mod):
                return (did, lbl, bind, True)
        did, lbl, bind = slots[0]
        return (did, lbl, bind, False)
    if live_freqs:
        for did, cur in live_freqs.items():
            if _freq_matches(cur, target_freq, target_mod):
                return (did, f"dev {did}", "", True)
        first_did = next(iter(live_freqs))
        return (first_did, f"dev {first_did}", "", False)
    return (None, "", "", False)


def _try_open_radio_ptt(  # noqa: PLR0913, PLR0917 - structured PTT dispatch
    settings: Any,
    dcs_dir: Path,
    ac: str,
    ptt_bind: str,
    expected_session: str,
    stop: threading.Event,
) -> bool:
    from dcsctl.adapters import dcs_tools  # noqa: PLC0415

    cmds = [c for c in dcs_tools.commands(dcs_dir, ac) if not c.unavailable]
    match = next((c for c in cmds if c.label.lower() == ptt_bind.lower()), None)
    if match is None:
        return False
    dcs_tools.execute(settings, dcs_tools.command_id(match), None, ac, expected_session, stop)
    stop.wait(0.35)
    return True


def _poll_radio_reply(
    dcs_dir: Path, expected_session: str, before_count: int, stop: threading.Event
) -> list[str]:
    new_msgs: list[str] = []
    start = time.monotonic()
    deadline = start + 4.5
    while time.monotonic() < deadline and not stop.is_set():
        cur_msgs = _read_radio_transcript(dcs_dir, expected_session)
        if len(cur_msgs) > before_count:
            new_msgs = cur_msgs[before_count:]
            non_player = [m for m in new_msgs if "player:" not in m.lower()]
            if len(new_msgs) >= 2 and non_player:
                break
            if non_player and (time.monotonic() - start) >= 1.5:
                break
            if len(new_msgs) == 1 and not non_player:
                deadline = min(start + 10.0, time.monotonic() + 5.5)
            elif len(new_msgs) == 1:
                deadline = min(start + 6.5, time.monotonic() + 2.5)
        stop.wait(0.25)
    return new_msgs


def execute_smart_radio(  # noqa: PLR0913 - structured live DCS radio/ATC executor
    settings: Any,
    steps: str,
    ids: tuple[int, ...],
    stop: threading.Event,
    *,
    expected_session: str,
    aircraft: str = "",
    station: str = "",
    frequency_mhz: float | None = None,
    radio: str = "",
) -> str:
    """Tune COMM1/COMM2 when Realistic Comms requires it, open the right radio PTT, and read back ATC."""
    dcs_dir = Path(settings.dcs_dir)
    status = bridge_status(dcs_dir)
    tune_only = steps.strip().lower() in ("tune", "tune_only")
    realistic = status.get("flight.radios.easy_comms", "").strip().lower() == "false"
    has_live_radios = any(status.get(f"flight.radios.{i}") for i in (1, 2, 3, 4))
    if not tune_only and not (
        station.strip()
        or frequency_mhz is not None
        or radio.strip()
        or (realistic and has_live_radios)
    ):
        return execute_radio_menu(dcs_dir, ids, True, stop, expected_session=expected_session)
    ac = aircraft or status.get("aircraft", "").strip()
    target = _pick_station_target(status, steps, station, frequency_mhz)
    tgt_freq, tgt_mod, tgt_lbl = target if target is not None else (None, "AM", "")
    dev_id, radio_lbl, ptt_bind, already_tuned = _select_radio_slot(
        ac, status, tgt_freq, radio, tgt_mod
    )
    notes: list[str] = []
    lbl_sfx = (
        f" ({tgt_lbl})"
        if (tgt_lbl and tgt_freq is not None and tgt_lbl != f"{tgt_freq:.3f} MHz")
        else ""
    )
    if tgt_freq is not None and dev_id is not None and not already_tuned:
        tune_res = execute_tune_radio(
            dcs_dir, dev_id, tgt_freq, tgt_mod, True, stop, expected_session=expected_session
        )
        if "unchanged" in tune_res.lower() or "off" in tune_res.lower():
            notes.append(f"{radio_lbl or f'dev {dev_id}'} tune unverified ({tune_res})")
        else:
            notes.append(
                f"Tuned {radio_lbl or f'dev {dev_id}'} to {tgt_freq:.3f} MHz {tgt_mod}{lbl_sfx}"
            )
        stop.wait(0.35)
    elif tgt_freq is not None and already_tuned:
        notes.append(
            f"{radio_lbl or f'dev {dev_id}'} already tuned to {tgt_freq:.3f} MHz {tgt_mod}{lbl_sfx}"
        )
    if tune_only:
        return ("; ".join(notes) + ".") if notes else "No matching radio/station found to tune."
    before_count = len(_read_radio_transcript(dcs_dir, expected_session))
    used_ptt = bool(
        ptt_bind
        and ids
        and ids[0] == 179
        and (realistic or bool(radio.strip()))
        and _try_open_radio_ptt(settings, dcs_dir, ac, ptt_bind, expected_session, stop)
    )
    rem_ids = ids[1:] if used_ptt else ids
    if rem_ids:
        execute_radio_menu(dcs_dir, rem_ids, True, stop, expected_session=expected_session)
    notes.append(
        f"Transmitted on {radio_lbl} ({len(rem_ids)} menu steps)"
        if used_ptt
        else f"Radio menu sequence ({len(ids)} steps) sent"
    )
    new_msgs = (
        _poll_radio_reply(dcs_dir, expected_session, before_count, stop)
        if has_live_radios and not stop.is_set()
        else []
    )
    if new_msgs:
        notes.append("Heard: " + " | ".join(m.split("\t", 2)[-1] for m in new_msgs[-3:]))
    elif (
        realistic
        and tgt_freq is None
        and steps.strip().lower().startswith(("atc", "tanker", "awacs"))
    ):
        notes.append("No ATC reply yet (verify radio frequency matches target station)")
    return "; ".join(notes) + "."
