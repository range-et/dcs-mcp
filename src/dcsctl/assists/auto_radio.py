# SPDX-License-Identifier: GPL-3.0-or-later
"""Smart DCS radio & ATC assist: auto-tune COMM1/COMM2, radio-specific PTT, and reply readback."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_tools, native_commands
from dcsctl.adapters.dcs_runtime import bridge_status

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


def execute_smart_radio(  # noqa: PLR0913 - structured live DCS radio/ATC assist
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
    """Auto-tune COMM1/COMM2 for Realistic Comms, open radio PTT, and read back ATC replies."""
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
        return native_commands.execute_radio_menu(
            dcs_dir, ids, True, stop, expected_session=expected_session
        )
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
        tune_res = native_commands.execute_tune_radio(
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
        native_commands.execute_radio_menu(
            dcs_dir, rem_ids, True, stop, expected_session=expected_session
        )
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
