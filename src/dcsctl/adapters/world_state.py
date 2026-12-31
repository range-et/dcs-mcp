# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared live Joker World Engine across DCS World, Falcon BMS, and Nuclear Option.

Maintains a thread-safe configurable rolling telemetry ring buffer, continuously reads
cached DCS-BIOS cockpit warnings/modes/clickable-RWR lamps without blocking on pause,
periodically refreshes live DCS tactical contacts in the background, and computes the
normalized FlightPhase + TrendSummary + cockpit alerts for shortlisting and coaching.
"""

from __future__ import annotations

import contextlib
from datetime import datetime
import math
import threading
import time
from pathlib import Path
from typing import Any, Literal

from dcsctl.adapters import (
    bios,
    bios_mirror,
    dcs_runtime,
    dcs_tools,
    highlight,
    tactical,
)
from dcsctl.adapters.srs_telemetry import SrsRadioSnapshot, format_srs_summary
from dcsctl.core.assists import (
    IR_MISSILE_TOKENS,
    FlightContext,
    SimId,
    ThreatState,
    format_flight_context,
    parse_dcs_flight_state,
    parse_dcs_threat_state,
)
from dcsctl.core.bios_catalog import BiosCatalog
from dcsctl.core.chat import ChatSettings
from dcsctl.core.dcsbios import ACFT_NAME
from dcsctl.core.errors import DcsctlError
from dcsctl.core.flight_phase import (
    DEFAULT_RING_MAX_SAMPLES,
    DEFAULT_RING_WINDOW_S,
    PhaseAssessment,
    TelemetrySample,
    TrendSummary,
    append_telemetry_sample,
    world_context_flow,
)
from dcsctl.core.gaze import (
    CameraPose,
    SwitchGazeTarget,
    WorldGazeCandidate,
    format_gaze_context,
)
from dcsctl.core.guided_coach import (
    CoachSession,
    advance_coach_session,
    build_coach_session,
    check_coach_step_done,
    format_coach_prompt,
    list_coach_procedures,
)
from dcsctl.core.models import StrictModel
from dcsctl.core.radar import (
    RadarPower,
    RadarState,
    format_radar_state,
    parse_indicators_radar_state,
)
from dcsctl.core.tactical import (
    TacticalSnapshot,
    compute_bra,
    find_player_shot_threats,
    format_gci_picture,
    is_ground_threat,
    nearest_friendly_divert,
    parse_tactical_tsv,
)

TACTICAL_REFRESH_INTERVAL_S = 1.0
TACTICAL_STALE_MAX_S = 30.0
_TACTICAL_PUSH_FRESH_S = 1.2

# Exact verified DCS-BIOS cockpit warning/caution/mode/clickable-RWR lamp specs.
_FA18_ALERT_LAMPS: tuple[tuple[str, str], ...] = (
    ("MASTER_CAUTION_LT", "MASTER CAUTION"),
    ("FIRE_LEFT_LT", "LEFT ENGINE FIRE"),
    ("FIRE_RIGHT_LT", "RIGHT ENGINE FIRE"),
    ("FIRE_APU_LT", "APU FIRE"),
    ("CLIP_FUEL_LO_LT", "FUEL LOW"),
    ("CLIP_FCES_LT", "FCS CAUTION"),
    ("CLIP_FCS_HOT_LT", "FCS HOT"),
    ("CLIP_CK_SEAT_LT", "CHECK SEAT"),
    ("CLIP_L_GEN_LT", "L GEN"),
    ("CLIP_R_GEN_LT", "R GEN"),
    ("LH_ADV_L_BLEED", "L BLEED"),
    ("LH_ADV_R_BLEED", "R BLEED"),
    ("ARRESTING_HOOK_LT", "HOOK TRANSIT/WARN"),
    ("LANDING_GEAR_HANDLE_LT", "GEAR WARN"),
)
_FA18_RWR_LAMPS: tuple[tuple[str, str, bool], ...] = (
    ("RH_ADV_CW", "RWR CW LAUNCH", True),
    ("RH_ADV_SAM", "RWR SAM", False),
    ("RH_ADV_AI", "RWR AI LOCK", False),
    ("RH_ADV_AAA", "RWR AAA", False),
)
_F16_ALERT_LAMPS: tuple[tuple[str, str], ...] = (
    ("LIGHT_MASTER_CAUTION", "MASTER CAUTION"),
    ("LIGHT_ENG_FIRE", "ENGINE FIRE"),
    ("LIGHT_GEAR_WARN", "GEAR WARN"),
    ("LIGHT_HOOK", "HOOK"),
)
_F16_RWR_LAMPS: tuple[tuple[str, str, bool], ...] = (
    ("LIGHT_RWR_MSL_LAUNCH", "RWR MISSILE LAUNCH", True),
    ("LIGHT_RWR_ACTIVITY", "RWR ACTIVITY", False),
)
_F14_ALERT_LAMPS: tuple[tuple[str, str], ...] = (
    ("PLT_MASTER_CAUTION", "MASTER CAUTION"),
    ("PLT_L_ENG_FIRE", "LEFT ENGINE FIRE"),
    ("PLT_R_ENG_FIRE", "RIGHT ENGINE FIRE"),
    ("PLT_WARN_LFUELLOW", "LEFT FUEL LOW"),
    ("PLT_WARN_RFUELLOW", "RIGHT FUEL LOW"),
    ("PLT_HOOK_LIGHT", "HOOK WARN"),
    ("PLT_GEAR_LIGHT", "GEAR TRANSIT"),
)
_F14_RWR_LAMPS: tuple[tuple[str, str, bool], ...] = (
    ("RIO_LAUNCH_LIGHT_1", "RWR MISSILE LAUNCH", True),
    ("PLT_HUD_LIGHT_SAM", "RWR SAM", False),
    ("PLT_HUD_LIGHT_AI", "RWR AI LOCK", False),
    ("PLT_HUD_LIGHT_AAA", "RWR AAA", False),
)
_COACH_HIGHLIGHT_ID = 9


def _append_enum_alert(
    alerts: list[str], val: int | None, prefix: str, labels: tuple[str, ...]
) -> None:
    if val is not None and 0 <= val < len(labels):
        alerts.append(f"{prefix} {labels[val]}")


class WorldSnapshot(StrictModel):
    """Unified normalized world-model snapshot for the active simulator session."""

    sim: SimId = "dcs"
    aircraft: str = ""
    session: str = ""
    context: FlightContext = FlightContext()
    threat: ThreatState = ThreatState()
    assessment: PhaseAssessment = PhaseAssessment()
    trend: TrendSummary = TrendSummary()
    cockpit_alerts: tuple[str, ...] = ()
    tactical_summary: str = ""
    mission_brief: str = ""
    gaze_text: str = ""
    world_gaze: tuple[WorldGazeCandidate, ...] = ()
    hostile_gaze: tuple[WorldGazeCandidate, ...] = ()
    gazed_switch: SwitchGazeTarget | None = None
    hostile_in_gaze: bool = False
    camera_pose: CameraPose | None = None
    radar_state: RadarState = RadarState()
    radio_messages: tuple[str, ...] = ()
    radios_summary: str = ""
    weather_summary: str = ""
    wall_time_str: str = ""
    model_time_s: float | None = None
    tactical_age_s: float | None = None
    flight_text: str = ""
    world_text: str = ""


def _read_int_field(catalog: BiosCatalog, memory: Any, identifier: str) -> int | None:
    ctrl = catalog.control(identifier)
    if ctrl is None or not ctrl.outputs:
        return None
    val = ctrl.outputs[0].read(memory)
    return val if isinstance(val, int) else None


def _apply_rwr_lamps(  # noqa: PLR0913 - shared clickable RWR extractor
    catalog: BiosCatalog,
    memory: Any,
    lamps: tuple[tuple[str, str, bool], ...],
    base_threat: ThreatState,
    alerts: list[str],
    *,
    lock_on_any: bool,
) -> ThreatState:
    rwr_hits = 0
    rwr_launch = base_threat.missile_launch
    rwr_lock = base_threat.radar_lock
    for cid, label, is_launch in lamps:
        if _read_int_field(catalog, memory, cid) == 1:
            alerts.append(label)
            rwr_hits += 1
            if lock_on_any or is_launch:
                rwr_lock = True
            if is_launch:
                rwr_launch = True
    if rwr_hits > 0:
        return base_threat.model_copy(
            update={
                "radar_lock": rwr_lock,
                "missile_launch": rwr_launch,
                "emitters": max(base_threat.emitters, rwr_hits),
            }
        )
    return base_threat


def _extract_fa18_cockpit(
    catalog: BiosCatalog,
    memory: Any,
    base_threat: ThreatState,
) -> tuple[list[str], ThreatState]:
    alerts = [
        label for cid, label in _FA18_ALERT_LAMPS if _read_int_field(catalog, memory, cid) == 1
    ]
    threat = _apply_rwr_lamps(
        catalog, memory, _FA18_RWR_LAMPS, base_threat, alerts, lock_on_any=True
    )
    if _read_int_field(catalog, memory, "LS_LOCK") == 1:
        alerts.append("RADAR LOCKED")
    if _read_int_field(catalog, memory, "LS_SHOOT") == 1:
        alerts.append("SHOOT CUE")
    m_arm = _read_int_field(catalog, memory, "MASTER_ARM_SW")
    if m_arm is not None:
        alerts.append("Master Arm ARM" if m_arm == 1 else "Master Arm SAFE")
    if _read_int_field(catalog, memory, "MASTER_MODE_AA_LT") == 1:
        alerts.append("Mode A/A")
    elif _read_int_field(catalog, memory, "MASTER_MODE_AG_LT") == 1:
        alerts.append("Mode A/G")
    if _read_int_field(catalog, memory, "HMD_OFF_BRT") == 0:
        alerts.append("HMD OFF")
    _append_enum_alert(
        alerts, _read_int_field(catalog, memory, "FLAP_SW"), "Flaps", ("FULL", "HALF", "AUTO")
    )
    _append_enum_alert(
        alerts,
        _read_int_field(catalog, memory, "CMSD_DISPENSE_SW"),
        "Dispenser",
        ("OFF", "ON", "BYPASS"),
    )
    if _read_int_field(catalog, memory, "RWR_LOWER_LT") == 0:
        alerts.append("RWR OFF")
    return alerts, threat


def _extract_f16_cockpit(
    catalog: BiosCatalog,
    memory: Any,
    base_threat: ThreatState,
) -> tuple[list[str], ThreatState]:
    alerts = [
        label for cid, label in _F16_ALERT_LAMPS if _read_int_field(catalog, memory, cid) == 1
    ]
    threat = _apply_rwr_lamps(
        catalog, memory, _F16_RWR_LAMPS, base_threat, alerts, lock_on_any=False
    )
    _append_enum_alert(
        alerts,
        _read_int_field(catalog, memory, "MASTER_ARM_SW"),
        "Master Arm",
        ("SIM", "OFF", "ARM"),
    )
    if _read_int_field(catalog, memory, "FCR_PWR_SW") == 0:
        alerts.append("FCR POWER OFF (NO RAD)")
    rf = _read_int_field(catalog, memory, "RF_SW")
    if rf == 0:
        alerts.append("RF SILENT (NO RAD)")
    elif rf == 1:
        alerts.append("RF QUIET (NO RAD)")
    return alerts, threat


def _extract_f14_cockpit(
    catalog: BiosCatalog,
    memory: Any,
    base_threat: ThreatState,
) -> tuple[list[str], ThreatState]:
    alerts = [
        label for cid, label in _F14_ALERT_LAMPS if _read_int_field(catalog, memory, cid) == 1
    ]
    threat = _apply_rwr_lamps(
        catalog, memory, _F14_RWR_LAMPS, base_threat, alerts, lock_on_any=True
    )
    _append_enum_alert(
        alerts,
        _read_int_field(catalog, memory, "PLT_MASTER_ARM_SW"),
        "Master Arm",
        ("ARM", "OFF", "TRAINING"),
    )
    return alerts, threat


def _load_fresh_tactical_snapshot(
    profile: Path, status: dict[str, str]
) -> tuple[TacticalSnapshot, float, float, float] | None:
    tpath = profile / "dcsctl" / "tactical.tsv"
    if not tpath.is_file():
        return None
    try:
        mtime_age_s = max(0.0, time.time() - tpath.stat().st_mtime)
        snap = parse_tactical_tsv(tpath.read_bytes()[:262144].decode("utf-8", errors="replace"))
        raw_mt = status.get("model_time", "")
        mt_delta = abs(float(raw_mt) - snap.model_time_s) if raw_mt else 0.0
        fresh_tac = (
            (mt_delta <= TACTICAL_STALE_MAX_S or (mtime_age_s <= 3.0 and mt_delta <= 180.0))
            if raw_mt
            else True
        )
        if snap.session != status.get("session", "") or not fresh_tac:
            return None
        raw_x = status.get("flight.self.Position.x", "")
        raw_z = status.get("flight.self.Position.z", "")
        raw_h = status.get("flight.self.Heading", "")
        if not (raw_x and raw_z and raw_h):
            return None
        ox, oz, oh = float(raw_x), float(raw_z), (float(raw_h) * 57.2957795) % 360.0
        if not all(math.isfinite(v) for v in (ox, oz, oh)):
            return None
        return snap, ox, oz, oh
    except (DcsctlError, OSError, ValueError):
        return None


def read_dcs_shot_threat(
    profile: Path, status: dict[str, str], base_threat: ThreatState
) -> tuple[ThreatState, str]:
    """Merge universal S_EVENT_SHOT missile-launch events targeting the player into ThreatState."""
    loaded = _load_fresh_tactical_snapshot(profile, status)
    if loaded is None:
        return base_threat, ""
    snap, ox, oz, oh = loaded
    shot = find_player_shot_threats(snap, ox, oz, oh)
    if not shot.get("active"):
        return base_threat, ""
    count = int(str(shot.get("count", 1)))
    brg_val = shot.get("bearing_deg")
    brg = float(str(brg_val)) if brg_val is not None else None
    weapon = str(shot.get("latest_weapon", "") or "missile")
    shooter = str(shot.get("shooter", "") or "hostile")
    is_ir = any(tok in weapon.lower().replace("-", "_") for tok in IR_MISSILE_TOKENS)
    updates: dict[str, Any] = {
        "missile_launch": True,
        "ir_threat": base_threat.ir_threat or is_ir,
        "radar_lock": base_threat.radar_lock if is_ir else True,
        "emitters": max(base_threat.emitters, count),
    }
    if base_threat.bearing_deg is None and brg is not None:
        updates["bearing_deg"] = brg
        updates["bearing_frame"] = "compass"
    return base_threat.model_copy(update=updates), f"MISSILE LAUNCH ({weapon} from {shooter})"


def _nearest_airborne_bandit(
    snap: TacticalSnapshot, ox: float, oz: float, oh: float
) -> tuple[float | None, int | None, int | None]:
    best: tuple[float, int, int] | None = None
    for c in snap.contacts:
        if (
            snap.own_coalition in (1, 2)
            and c.coalition in (1, 2)
            and c.coalition != snap.own_coalition
            and not is_ground_threat(c)
        ):
            bra = compute_bra(ox, oz, oh, c.x, c.y, c.z)
            rng = round(float(bra["range_nm"]), 1)
            if best is None or rng < best[0]:
                best = (
                    rng,
                    round(float(bra["bearing_deg"])) % 360,
                    round(float(bra["altitude_ft"])),
                )
    return best if best is not None else (None, None, None)


def _parse_dcs_tactical_full(
    profile: Path, status: dict[str, str]
) -> tuple[str, str, float | None, float | None, int | None, int | None]:
    loaded = _load_fresh_tactical_snapshot(profile, status)
    if loaded is None:
        return "", "", None, None, None, None
    snap, ox, oz, oh = loaded
    tpath = profile / "dcsctl" / "tactical.tsv"
    tac_age_s: float | None = None
    with contextlib.suppress(OSError):
        tac_age_s = round(max(0.0, time.time() - tpath.stat().st_mtime), 1)
    pic = format_gci_picture(snap.contacts, snap.own_coalition, ox, oz, oh)
    fabs = tuple(
        ab
        for ab in snap.airbases
        if snap.own_coalition not in (1, 2) or ab.coalition == snap.own_coalition
    )
    ship_kw = (
        "cvn",
        "stennis",
        "roosevelt",
        "lincoln",
        "washington",
        "truman",
        "forrestal",
        "kuznecov",
        "kuznetsov",
        "tarawa",
        "carrier",
    )
    carriers = tuple(ab for ab in fabs if ab.category == "CARRIER")
    ships = carriers or tuple(
        ab
        for ab in fabs
        if ab.category == "SHIP" or (not ab.category and any(k in ab.name.lower() for k in ship_kw))
    )
    lands = tuple(
        ab
        for ab in fabs
        if ab.category in ("AIRDROME", "HELIPAD") or (not ab.category and ab not in ships)
    )
    nav_parts: list[str] = []
    if ships:
        ship_div = nearest_friendly_divert(ships, ox, oz, oh)
        if ship_div:
            nav_parts.append(
                f"Carrier: {ship_div['airbase']} ({float(str(ship_div['range_nm'])):.1f} nm, "
                f"brg {round(float(str(ship_div['bearing_deg']))) % 360:03d})."
            )
    div = nearest_friendly_divert(lands or fabs, ox, oz, oh)
    if div:
        nav_parts.append(
            f"Nearest friendly: {div['airbase']} ({float(str(div['range_nm'])):.1f} nm, "
            f"brg {round(float(str(div['bearing_deg']))) % 360:03d})."
        )
    dtxt = f" {' '.join(nav_parts)}" if nav_parts else ""
    b_nm, b_brg, b_alt = _nearest_airborne_bandit(snap, ox, oz, oh)
    return f"{pic}{dtxt}", snap.mission_brief.strip(), tac_age_s, b_nm, b_brg, b_alt


def _parse_dcs_tactical_details(
    profile: Path, status: dict[str, str]
) -> tuple[str, float | None, int | None, int | None]:
    tac, _brief, _age, b_nm, b_brg, b_alt = _parse_dcs_tactical_full(profile, status)
    return tac, b_nm, b_brg, b_alt


def _parse_dcs_tactical_file(profile: Path, status: dict[str, str]) -> str:
    tac, brief, _age, _b_nm, _b_brg, _b_alt = _parse_dcs_tactical_full(profile, status)
    if not tac:
        return ""
    return f"Mission brief: {brief} | {tac}" if brief else tac


def _parse_optional_deg(status: dict[str, str], key: str) -> float | None:
    raw = status.get(key, "")
    if not raw:
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return round(math.degrees(val), 1) if math.isfinite(val) else None


def _parse_float(raw: str) -> float | None:
    if not raw:
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _parse_dcs_camera_pose(status: dict[str, str]) -> CameraPose | None:
    px = _parse_float(status.get("flight.cam.px", ""))
    py = _parse_float(status.get("flight.cam.py", ""))
    pz = _parse_float(status.get("flight.cam.pz", ""))
    xx = _parse_float(status.get("flight.cam.xx", ""))
    xy = _parse_float(status.get("flight.cam.xy", ""))
    xz = _parse_float(status.get("flight.cam.xz", ""))
    if px is None or py is None or pz is None or xx is None or xy is None or xz is None:
        return None
    return CameraPose(
        px=px,
        py=py,
        pz=pz,
        xx=xx,
        xy=xy,
        xz=xz,
        yx=_parse_float(status.get("flight.cam.yx", "")) or 0.0,
        yy=_parse_float(status.get("flight.cam.yy", "")) or 1.0,
        yz=_parse_float(status.get("flight.cam.yz", "")) or 0.0,
        zx=_parse_float(status.get("flight.cam.zx", "")) or 0.0,
        zy=_parse_float(status.get("flight.cam.zy", "")) or 0.0,
        zz=_parse_float(status.get("flight.cam.zz", "")) or 1.0,
        self_x=_parse_float(status.get("flight.self.Position.x", "")) or 0.0,
        self_y=_parse_float(status.get("flight.self.Position.y", "")) or 0.0,
        self_z=_parse_float(status.get("flight.self.Position.z", "")) or 0.0,
        heading_rad=_parse_float(status.get("flight.self.Heading", "")) or 0.0,
        pitch_rad=_parse_float(status.get("flight.self.Pitch", "")) or 0.0,
        bank_rad=_parse_float(status.get("flight.self.Bank", "")) or 0.0,
        phase=status.get("phase", "simulation"),
        menu_open=status.get("flight.cam.menu_open") == "true",
    )


def _parse_gaze_prefix(
    status: dict[str, str], prefix: str, max_idx: int
) -> list[WorldGazeCandidate]:
    hits: list[WorldGazeCandidate] = []
    cat_map: dict[str, Literal["air", "ship", "ground", "airfield"]] = {
        "air": "air",
        "heli": "air",
        "ship": "ship",
        "carrier": "ship",
        "ground": "ground",
        "static": "ground",
        "unit": "ground",
        "airfield": "airfield",
        "airdrome": "airfield",
        "helipad": "airfield",
    }
    coal_map: dict[str, Literal["hostile", "friendly", "neutral", "unknown"]] = {
        "hostile": "hostile",
        "enemies": "hostile",
        "friendly": "friendly",
        "allies": "friendly",
        "neutral": "neutral",
        "unknown": "unknown",
    }
    for idx in range(1, max_idx + 1):
        raw = status.get(f"{prefix}.{idx}", "").strip()
        if not raw:
            continue
        parts = raw.split("|")
        if len(parts) < 6:
            continue
        rng = _parse_float(parts[4])
        ang = _parse_float(parts[5])
        if rng is None or ang is None:
            continue
        cat = cat_map.get(parts[2].strip().lower(), "air")
        coal = coal_map.get(parts[3].strip().lower(), "unknown")
        alt = _parse_float(parts[6]) if len(parts) > 6 else None
        spd = _parse_float(parts[7]) if len(parts) > 7 else None
        aspect = parts[8].strip() if len(parts) > 8 else ""
        obj_id = parts[9].strip() if len(parts) > 9 else ""
        hits.append(
            WorldGazeCandidate(
                name=parts[0].strip() or parts[1].strip() or "contact",
                unit_type=parts[1].strip(),
                category=cat,
                coalition=coal,
                range_nm=rng,
                look_deg=ang,
                alt_ft=alt,
                aspect=aspect,
                speed_kt=spd,
                obj_id=obj_id,
            )
        )
    return hits


def _inverse_gaze_score(cand: WorldGazeCandidate) -> float:
    return 1.0 / ((1.0 + max(0.0, cand.look_deg) / 3.0) * (1.0 + max(0.0, cand.range_nm) / 15.0))


def _parse_dcs_world_gaze(status: dict[str, str]) -> tuple[WorldGazeCandidate, ...]:
    return tuple(_parse_gaze_prefix(status, "flight.gaze.world", 3))


def _parse_dcs_hostile_gaze(status: dict[str, str]) -> tuple[WorldGazeCandidate, ...]:
    raw_hits = _parse_gaze_prefix(status, "flight.gaze.hostile", 5)
    if not raw_hits:
        raw_hits = _parse_gaze_prefix(status, "flight.gaze.world", 3)
    hostiles = [c for c in raw_hits if c.category == "air" and c.coalition == "hostile"]
    hostiles.sort(key=lambda c: (-_inverse_gaze_score(c), c.look_deg, c.range_nm))
    return tuple(hostiles)


_BIOS_RADAR_MODES: tuple[tuple[str, str], ...] = (
    ("RIO_DDD_LIGHT_PDSTT_1", "PDSTT"),
    ("RIO_DDD_LIGHT_PDSTT_2", "PDSTT"),
    ("RIO_DDD_LIGHT_PSTT_1", "PSTT"),
    ("RIO_DDD_LIGHT_PSTT_2", "PSTT"),
    ("RIO_RADAR_PDSTT", "PDSTT"),
    ("RIO_RADAR_PSTT", "PSTT"),
    ("RIO_DDD_LIGHT_TWS_AUTO_1", "TWS_AUTO"),
    ("RIO_DDD_LIGHT_TWS_AUTO_2", "TWS_AUTO"),
    ("RIO_DDD_LIGHT_TWS_MAN_1", "TWS_MAN"),
    ("RIO_DDD_LIGHT_TWS_MAN_2", "TWS_MAN"),
    ("RIO_RADAR_TWSAUTO", "TWS_AUTO"),
    ("RIO_RADAR_TWSMAN", "TWS_MAN"),
    ("RIO_RADAR_RWS", "RWS"),
    ("RIO_RADAR_PDSRCH", "PDSRCH"),
    ("RIO_RADAR_PULSE", "PULSE"),
    ("RAD_PSIC", "STT"),
)
_BIOS_RADAR_SCALES: tuple[tuple[str, int], ...] = (
    ("RIO_RADAR_5", 5),
    ("RIO_RADAR_10", 10),
    ("RIO_RADAR_20", 20),
    ("RIO_RADAR_50", 50),
    ("RIO_RADAR_100", 100),
    ("RIO_RADAR_200", 200),
)
_BIOS_LOCK_FIELDS: tuple[str, ...] = (
    "LS_LOCK",
    "PLT_SEAM_LOCK",
    "RIO_TID_TRACKHOLD_LIGHT",
    "RIO_DDD_LIGHT_PDSTT_1",
    "RIO_DDD_LIGHT_PDSTT_2",
    "RIO_DDD_LIGHT_PSTT_1",
    "RIO_DDD_LIGHT_PSTT_2",
    "RIO_RADAR_PDSTT",
    "RIO_RADAR_PSTT",
    "RAD_PSIC",
)


def _read_bios_radar_power(catalog: BiosCatalog, memory: Any) -> str:
    rdr_sw = _read_int_field(catalog, memory, "RADAR_SW")
    if rdr_sw is not None:
        return "off" if rdr_sw == 0 else ("stby" if rdr_sw == 1 else "opr")
    fcr_sw = _read_int_field(catalog, memory, "FCR_PWR_SW")
    rf_sw = _read_int_field(catalog, memory, "RF_SW")
    if fcr_sw == 0 or rf_sw == 0:
        return "off"
    if rf_sw == 1:
        return "stby"
    if fcr_sw == 1 and rf_sw == 2:
        return "opr"
    wcs_pw = _read_int_field(catalog, memory, "RIO_HCS_WCS_PW_L")
    if wcs_pw is not None and wcs_pw >= 1:
        return "opr"
    return ""


def _read_bios_master_arm(catalog: BiosCatalog, memory: Any, aircraft: str) -> str:
    ma = _read_int_field(catalog, memory, "MASTER_ARM_SW")
    if ma is not None:
        if aircraft.startswith("F-16"):
            return "ARM" if ma == 2 else ("SAFE" if ma == 1 else "SIM")
        return "ARM" if ma >= 1 else "SAFE"
    plt_ma = _read_int_field(catalog, memory, "PLT_MASTER_ARM_SW")
    if plt_ma is not None:
        return "ARM" if plt_ma == 0 else ("SAFE" if plt_ma == 1 else "SIM")
    return ""


def _read_bios_radar_fields(
    catalog: BiosCatalog, memory: Any, aircraft: str = ""
) -> dict[str, Any]:
    """Data-driven DCS-BIOS radar/sensor reader across all installed DCS-BIOS modules."""
    out: dict[str, Any] = {}
    pwr = _read_bios_radar_power(catalog, memory)
    if pwr:
        out["power"] = pwr
    mode = next(
        (m for cid, m in _BIOS_RADAR_MODES if _read_int_field(catalog, memory, cid) == 1), ""
    )
    if mode:
        out["mode"] = mode
    scale = next(
        (s for cid, s in _BIOS_RADAR_SCALES if _read_int_field(catalog, memory, cid) == 1), None
    )
    if scale is not None:
        out["range_scale_nm"] = scale
    if any(_read_int_field(catalog, memory, cid) == 1 for cid in _BIOS_LOCK_FIELDS):
        out["locked"] = True
    if _read_int_field(catalog, memory, "LS_SHOOT") == 1:
        out["shoot_cue"] = True
    elev_raw = _read_int_field(catalog, memory, "THROTTLE_RADAR_ELEV")
    if elev_raw is not None:
        out["elev_axis_pct"] = round(max(0.0, min(100.0, elev_raw / 655.35)), 1)
    if _read_int_field(catalog, memory, "MASTER_MODE_AA_LT") == 1:
        out["master_mode"] = "A/A"
    elif _read_int_field(catalog, memory, "MASTER_MODE_AG_LT") == 1:
        out["master_mode"] = "A/G"
    ma_lbl = _read_bios_master_arm(catalog, memory, aircraft)
    if ma_lbl:
        out["master_arm"] = ma_lbl
    hmd = _read_int_field(catalog, memory, "HMD_OFF_BRT")
    if hmd is not None:
        out["hmd_on"] = hmd > 0
    return out


def _read_indicators_file(profile: Path, session: str) -> dict[str, Any]:
    ind_path = profile / "dcsctl" / "indicators.txt"
    raw = ""
    for attempt in range(3):
        try:
            if not ind_path.is_file():
                if attempt < 2:
                    time.sleep(0.02)
                    continue
                return {}
            raw = ind_path.read_bytes()[:32768].decode("utf-8", errors="replace")
            break
        except OSError:
            if attempt < 2:
                time.sleep(0.02)
                continue
            return {}
    if not raw:
        return {}
    first_lines = raw.splitlines()[:4]
    file_sess = ""
    for ln in first_lines:
        if ln.startswith("session="):
            file_sess = ln.split("=", 1)[1].strip()
            break
    if session and file_sess and file_sess != session:
        return {}
    return parse_indicators_radar_state(raw)


def _parse_export_tracks_and_lock(status: dict[str, str], out: dict[str, Any]) -> None:
    tracks: list[tuple[str, float, str]] = []
    for idx in range(1, 7):
        tp = status.get(f"flight.radar.tracks.{idx}", "").strip().split("|")
        trng = _parse_float(tp[1]) if len(tp) > 1 else None
        if trng is not None and trng > 0.05:
            tracks.append((tp[0].strip(), round(trng, 1), tp[5].strip() if len(tp) > 5 else ""))
    lc = _parse_float(status.get("flight.radar.locked_count", ""))
    if lc is not None and lc >= 1:
        out["locked"] = True
        lp = status.get("flight.radar.locked.1", "").strip().split("|")
        if lp and lp[0]:
            out["locked_target_id"] = lp[0]
        if len(lp) > 1 and (lr := _parse_float(lp[1])) is not None and lr > 0.05:
            out["locked_range_nm"] = round(lr, 1)
        elif tracks:
            hit = next((t for t in tracks if t[2] in ("8", "12", "24")), tracks[0])
            if not out.get("locked_target_id") and hit[0]:
                out["locked_target_id"] = hit[0]
            out["locked_range_nm"] = hit[1]
    tc = _parse_float(status.get("flight.radar.track_count", ""))
    if tc is not None and tc > 0:
        out["track_count"] = int(tc)


def _parse_export_radar_fields(status: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    raw_on = status.get("flight.radar.on", "").strip().lower()
    if raw_on in ("true", "false"):
        out["power"] = "opr" if raw_on == "true" else "off"
    submode = status.get("flight.navigation.SystemMode.submode", "").strip().upper()
    if submode and submode not in ("NO_SUBMODE", "NONE"):
        out["mode"] = submode
    master = status.get("flight.navigation.SystemMode.master", "").strip().upper()
    if master in ("BVR", "CAC", "LNG", "BORE", "HELMET", "FI0"):
        out["master_mode"] = "A/A"
    elif master == "A2G":
        out["master_mode"] = "A/G"
    elif master == "NAV" or submode in ("ARRIVAL", "ROUTE", "ENROUTE", "RETURN", "LANDING", "ILS"):
        out["master_mode"] = "NAV"
    scale_m = _parse_float(status.get("flight.radar.scale_m", ""))
    if scale_m is not None and scale_m > 0:
        out["range_scale_nm"] = round(scale_m / 1852.0)
    scan_elev = _parse_float(status.get("flight.radar.scan_elev_deg", ""))
    if scan_elev is not None:
        out["elev_deg"] = round(scan_elev, 1)
    if status.get("flight.radar.launch_auth", "").strip().lower() == "true":
        out["shoot_cue"] = True
    _parse_export_tracks_and_lock(status, out)
    return out


def _parse_dcs_radar_state(
    profile: Path,
    status: dict[str, str],
    bios_info: dict[str, Any] | None = None,
) -> RadarState:
    """Synthesize universal cross-module RadarState from Export.lua, indicators.txt, and BIOS."""
    merged = _parse_export_radar_fields(status)
    sources: list[str] = ["export"] if merged else []
    ind_info = _read_indicators_file(profile, status.get("session", ""))
    if ind_info:
        sources.append("indicators")
        for k, v in ind_info.items():
            if v not in ("", None) and (
                k not in merged or k in ("mode", "range_scale_nm", "power")
            ):
                merged[k] = v
    if bios_info:
        sources.append("bios")
        for k, v in bios_info.items():
            if k in ("locked", "shoot_cue") and v:
                merged[k] = True
            elif k not in merged and v not in ("", None):
                merged[k] = v
    pwr_raw = str(merged.get("power", "unknown")).lower()
    power: RadarPower = pwr_raw if pwr_raw in ("off", "stby", "opr") else "unknown"  # type: ignore[assignment]
    return RadarState(
        power=power,
        mode=str(merged.get("mode", "")),
        range_scale_nm=merged.get("range_scale_nm"),
        elev_deg=merged.get("elev_deg"),
        elev_band_ft=merged.get("elev_band_ft"),
        elev_axis_pct=merged.get("elev_axis_pct"),
        locked=bool(merged.get("locked", False)),
        locked_friendly=bool(merged.get("locked_friendly", False)),
        go_stt=bool(merged.get("go_stt", False)),
        shoot_cue=bool(merged.get("shoot_cue", False)),
        locked_target_id=str(merged.get("locked_target_id", "")),
        locked_range_nm=merged.get("locked_range_nm"),
        locked_rmax_nm=merged.get("locked_rmax_nm"),
        locked_alt_ft=merged.get("locked_alt_ft"),
        track_count=int(merged.get("track_count", 0) or 0),
        master_mode=str(merged.get("master_mode", "")),
        master_arm=str(merged.get("master_arm", "")),
        hmd_on=merged.get("hmd_on"),
        active_weapon=str(merged.get("active_weapon", "")),
        radar_page_visible=merged.get("radar_page_visible"),
        source="+".join(sources),
    )


_AIRCRAFT_RADIO_LABELS: dict[str, dict[int, str]] = {
    "FA-18C_hornet": {38: "COMM1", 39: "COMM2"},
    "F-16C_50": {36: "COM1 UHF", 38: "COM2 VHF"},
    "F-14B": {3: "UHF1 ARC-159", 4: "UHF2 ARC-182"},
    "F-14A-135-GR": {3: "UHF1 ARC-159", 4: "UHF2 ARC-182"},
    "F-14BU": {3: "UHF1 ARC-159", 4: "UHF2 ARC-182"},
    "A-10C_2": {55: "ARC-210", 54: "UHF", 56: "VHF FM"},
    "AV8BNA": {2: "COMM1", 3: "COMM2"},
    "A-4E-C": {5: "UHF"},
    "P-51D": {24: "VHF"},
    "TF-51D": {24: "VHF"},
}


def _parse_dcs_stations(status: dict[str, str]) -> list[tuple[str, str, float, str, str]]:
    out: list[tuple[str, str, float, str, str]] = []
    for idx in range(1, 7):
        raw = status.get(f"flight.stations.{idx}", "").strip()
        if not raw:
            continue
        parts = raw.split("|")
        if len(parts) >= 4:
            fm = _parse_float(parts[2])
            if fm is not None:
                tac = parts[4].strip() if len(parts) > 4 else ""
                out.append(
                    (
                        parts[0].strip(),
                        parts[1].strip().upper(),
                        fm,
                        parts[3].strip().upper() or "AM",
                        tac,
                    )
                )
    return out


def _parse_dcs_radios(status: dict[str, str], srs_snap: SrsRadioSnapshot | None = None) -> str:
    ac = status.get("aircraft", "").strip()
    labels = _AIRCRAFT_RADIO_LABELS.get(ac, {})
    stations = _parse_dcs_stations(status)
    entries: list[str] = []
    for idx in (1, 2, 3, 4):
        raw = status.get(f"flight.radios.{idx}", "").strip()
        if not raw:
            continue
        parts = raw.split("|")
        if len(parts) >= 4:
            did_s = parts[0].strip()
            did_i = int(did_s) if did_s.isdigit() else -1
            lbl = labels.get(did_i, f"dev {did_s}")
            fm = _parse_float(parts[1])
            state = "ON" if parts[3].strip().lower() in ("true", "1", "on") else "OFF"
            matched = ""
            if fm is not None:
                hit = next((s for s in stations if abs(s[2] - fm) <= 0.015), None)
                if hit is not None:
                    matched = f" [{hit[0]} {hit[1]}]"
            entries.append(f"{lbl} {parts[1].strip()} MHz {parts[2].strip()} ({state}){matched}")
    if not entries and srs_snap is not None:
        return format_srs_summary(srs_snap)
    summary = "; ".join(entries)
    easy_raw = status.get("flight.radios.easy_comms", "").strip().lower()
    if easy_raw == "false" and summary:
        summary += " [Realistic Comms]"
    if stations:
        st_strs = [
            f"{nm} ({role}) {fm:.3f} {mod}" + (f" TCN {tac}" if tac else "")
            for nm, role, fm, mod, tac in stations[:5]
        ]
        station_part = "Stations: " + "; ".join(st_strs)
        summary = f"{summary} | {station_part}" if summary else station_part
    return summary


def _parse_dcs_radio_messages(profile: Path, status: dict[str, str]) -> tuple[str, ...]:
    msgs: list[str] = []
    for idx in (1, 2, 3):
        raw = status.get(f"flight.radio_msg.{idx}", "").strip()
        if raw:
            msgs.append(raw)
    if msgs:
        return tuple(msgs)
    rpath = profile / "dcsctl" / "radio-messages.tsv"
    if not rpath.is_file():
        return ()
    with contextlib.suppress(OSError):
        lines = [
            ln.strip()
            for ln in rpath.read_bytes()[:16384].decode("utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
        if not lines:
            return ()
        expected_sess = status.get("session", "").strip()
        if lines[0].startswith("1\t"):
            header_sess = lines[0].split("\t", 1)[1].strip()
            if expected_sess and header_sess and header_sess != expected_sess:
                return ()
            lines = lines[1:]
        return tuple(lines[-3:])
    return ()


def _parse_dcs_weather(status: dict[str, str]) -> str:
    parts: list[str] = []
    qnh_in = _parse_float(status.get("flight.weather.qnh_inhg", ""))
    qnh_hpa = _parse_float(status.get("flight.weather.qnh_hpa", ""))
    if qnh_in is not None and qnh_hpa is not None:
        parts.append(f"QNH {qnh_in:.2f} inHg ({round(qnh_hpa)} hPa)")
    elif qnh_in is not None:
        parts.append(f"QNH {qnh_in:.2f} inHg")
    wdir = _parse_float(status.get("flight.weather.wind_dir_deg", ""))
    wkt = _parse_float(status.get("flight.weather.wind_kt", ""))
    if wdir is not None and wkt is not None:
        parts.append(f"wind {round(wdir) % 360:03d}/{round(wkt)} kt")
    rwy = (
        status.get("flight.weather.runway_name", "").strip()
        or status.get("flight.weather.runway", "").strip()
    )
    rwy_hdg = _parse_float(status.get("flight.weather.runway_hdg_deg", ""))
    if rwy and rwy_hdg is not None:
        parts.append(f"RWY {rwy} ({round(rwy_hdg) % 360:03d})")
    elif rwy:
        parts.append(f"RWY {rwy}")
    return ", ".join(parts)


class WorldEngine:
    """Thread-safe cross-sim rolling world model with cached BIOS alerts and tactical refresh."""

    def __init__(
        self,
        *,
        window_s: float = DEFAULT_RING_WINDOW_S,
        max_samples: int = DEFAULT_RING_MAX_SAMPLES,
        tactical_interval_s: float = TACTICAL_REFRESH_INTERVAL_S,
    ) -> None:
        self._lock = threading.Lock()
        self._window_s = max(1.0, float(window_s))
        self._max_samples = max(2, int(max_samples))
        self._tactical_interval_s = max(1.0, float(tactical_interval_s))
        self._ring: tuple[TelemetrySample, ...] = ()
        self._catalog_cache: dict[tuple[str, str], BiosCatalog | None] = {}
        self._last_tac_refresh_at = 0.0
        self._tac_refreshing = False
        self._latest: WorldSnapshot | None = None
        self._gazed_switch: SwitchGazeTarget | None = None
        self._srs_snapshot: SrsRadioSnapshot | None = None
        self._pinned_gaze: tuple[WorldGazeCandidate, ...] = ()
        self._pinned_gaze_until = 0.0
        self._pinned_gaze_key: tuple[str, str] = ("", "")

    def pin_gaze_snapshot(self, ttl_s: float = 8.0) -> None:
        with self._lock:
            snap = self._latest
            if snap is not None and snap.hostile_gaze:
                self._pinned_gaze = snap.hostile_gaze
                self._pinned_gaze_until = time.monotonic() + max(0.5, float(ttl_s))
                self._pinned_gaze_key = (snap.session, snap.aircraft)
            else:
                self._pinned_gaze = ()
                self._pinned_gaze_until = 0.0
                self._pinned_gaze_key = ("", "")

    def clear_pinned_gaze(self) -> None:
        with self._lock:
            self._pinned_gaze = ()
            self._pinned_gaze_until = 0.0
            self._pinned_gaze_key = ("", "")

    def pinned_hostile_gaze(self) -> tuple[WorldGazeCandidate, ...]:
        with self._lock:
            if self._pinned_gaze and time.monotonic() <= self._pinned_gaze_until:
                return self._pinned_gaze
            self._pinned_gaze = ()
            return ()

    def consume_pinned_hostile_gaze(
        self, session: str = "", aircraft: str = ""
    ) -> tuple[WorldGazeCandidate, ...]:
        with self._lock:
            if (
                self._pinned_gaze
                and time.monotonic() <= self._pinned_gaze_until
                and (not session or self._pinned_gaze_key[0] == session)
                and (not aircraft or self._pinned_gaze_key[1] == aircraft)
            ):
                out = self._pinned_gaze
                self._pinned_gaze = ()
                self._pinned_gaze_until = 0.0
                return out
            self._pinned_gaze = ()
            return ()

    def set_window_s(self, window_s: float) -> None:
        with self._lock:
            self._window_s = max(1.0, float(window_s))

    def set_gazed_switch(self, switch: SwitchGazeTarget | None) -> None:
        with self._lock:
            self._gazed_switch = switch

    def get_gazed_switch(self) -> SwitchGazeTarget | None:
        with self._lock:
            return self._gazed_switch

    def set_srs_snapshot(self, snapshot: SrsRadioSnapshot | None) -> None:
        with self._lock:
            self._srs_snapshot = snapshot

    def latest(self) -> WorldSnapshot | None:
        with self._lock:
            return self._latest

    def _get_bios_catalog(self, profile: Path, aircraft: str) -> BiosCatalog | None:
        key = (str(profile), aircraft)
        with self._lock:
            if key in self._catalog_cache:
                return self._catalog_cache[key]
        cat: BiosCatalog | None = None
        try:
            defs = bios.definitions(profile)
            if defs.is_dir():
                cat = bios.load_catalog(defs, aircraft)
        except (DcsctlError, OSError, ValueError):
            return None
        if cat is not None:
            with self._lock:
                self._catalog_cache[key] = cat
        return cat

    def read_dcs_cockpit_state(
        self,
        profile: Path,
        status: dict[str, str],
        base_threat: ThreatState,
    ) -> tuple[tuple[str, ...], ThreatState]:
        """Non-blocking read of cached DCS-BIOS cockpit warnings/modes/clickable RWR lamps."""
        aircraft = status.get("aircraft", "").strip()
        session = status.get("session", "").strip()
        if not aircraft or not session:
            return (), base_threat
        is_f14 = aircraft.startswith("F-14")
        if aircraft not in ("FA-18C_hornet", "F-16C_50") and not is_f14:
            return (), base_threat
        bios_ac = "F-14B" if is_f14 else aircraft
        catalog = self._get_bios_catalog(profile, bios_ac)
        if catalog is None:
            return (), base_threat
        memory, frames = bios_mirror.get_mirror().peek(session, aircraft)
        if frames <= 0:
            return (), base_threat
        actual = memory.string(ACFT_NAME)
        if actual and actual != aircraft and not (is_f14 and actual.startswith("F-14")):
            return (), base_threat
        if aircraft == "FA-18C_hornet":
            alerts, threat = _extract_fa18_cockpit(catalog, memory, base_threat)
        elif aircraft == "F-16C_50":
            alerts, threat = _extract_f16_cockpit(catalog, memory, base_threat)
        else:
            alerts, threat = _extract_f14_cockpit(catalog, memory, base_threat)
        return tuple(alerts), threat

    def read_dcs_bios_radar_info(self, profile: Path, status: dict[str, str]) -> dict[str, Any]:
        """Data-driven cached DCS-BIOS radar/sensor read across all installed DCS-BIOS modules."""
        aircraft = status.get("aircraft", "").strip()
        session = status.get("session", "").strip()
        if not aircraft or not session:
            return {}
        is_f14 = aircraft.startswith("F-14")
        bios_ac = "F-14B" if is_f14 else aircraft
        catalog = self._get_bios_catalog(profile, bios_ac)
        if catalog is None:
            return {}
        memory, frames = bios_mirror.get_mirror().peek(session, aircraft)
        if frames <= 0:
            return {}
        actual = memory.string(ACFT_NAME)
        if actual and actual != aircraft and not (is_f14 and actual.startswith("F-14")):
            return {}
        return _read_bios_radar_fields(catalog, memory, aircraft)

    def read_dcs_bios_values(
        self,
        profile: Path,
        aircraft: str,
        session: str,
        fields: tuple[str, ...],
    ) -> dict[str, int]:
        """Non-blocking read of specific DCS-BIOS integer fields for guided-coach detection."""
        clean_fields = tuple(f for f in fields if f)
        if not aircraft or not session or not clean_fields:
            return {}
        bios_ac = "F-14B" if aircraft.startswith("F-14") else aircraft
        catalog = self._get_bios_catalog(profile, bios_ac)
        if catalog is None:
            return {}
        memory, frames = bios_mirror.get_mirror().peek(session, aircraft)
        if frames <= 0:
            return {}
        actual = memory.string(ACFT_NAME)
        if (
            actual
            and actual != aircraft
            and not (aircraft.startswith("F-14") and actual.startswith("F-14"))
        ):
            return {}
        out: dict[str, int] = {}
        for cid in clean_fields:
            val = _read_int_field(catalog, memory, cid)
            if val is not None:
                out[cid] = val
        return out

    def _tactical_file_fresh(self, profile: Path, status: dict[str, str]) -> bool:
        loaded = _load_fresh_tactical_snapshot(profile, status)
        if loaded is None:
            return False
        tpath = profile / "dcsctl" / "tactical.tsv"
        with contextlib.suppress(OSError):
            if (time.time() - tpath.stat().st_mtime) <= _TACTICAL_PUSH_FRESH_S:
                return True
        raw_mt = status.get("model_time", "")
        return (
            abs(float(raw_mt) - loaded[0].model_time_s) <= _TACTICAL_PUSH_FRESH_S
            if raw_mt
            else False
        )

    def maybe_refresh_tactical_async(self, profile: Path, status: dict[str, str]) -> None:
        """Kick off a non-blocking DCS tactical.tsv refresh when unpaused in SP and stale."""
        if (
            status.get("phase") != "simulation"
            or status.get("multiplayer") == "true"
            or status.get("paused") == "true"
            or not status.get("session")
            or self._tactical_file_fresh(profile, status)
        ):
            return
        now = time.monotonic()
        with self._lock:
            if (
                self._tac_refreshing
                or (now - self._last_tac_refresh_at) < self._tactical_interval_s
            ):
                return
            self._tac_refreshing = True
            self._last_tac_refresh_at = now

        def _worker() -> None:
            try:
                tactical.fetch_tactical_snapshot(profile)
            except (DcsctlError, OSError, ValueError):
                pass
            finally:
                with self._lock:
                    self._tac_refreshing = False

        threading.Thread(target=_worker, name="joker-tactical-refresh", daemon=True).start()

    def record_sample(  # noqa: PLR0913 - explicit normalized telemetry fields
        self,
        context: FlightContext,
        threat: ThreatState,
        *,
        timestamp_s: float | None = None,
        pitch_deg: float | None = None,
        bank_deg: float | None = None,
        nearest_bandit_nm: float | None = None,
        nearest_bandit_brg: int | None = None,
        nearest_bandit_alt_ft: int | None = None,
        tactical_summary: str = "",
        mission_brief: str = "",
        cockpit_alerts: tuple[str, ...] = (),
        gaze_text: str = "",
        world_gaze: tuple[WorldGazeCandidate, ...] = (),
        hostile_gaze: tuple[WorldGazeCandidate, ...] = (),
        gazed_switch: SwitchGazeTarget | None = None,
        hostile_in_gaze: bool = False,
        camera_pose: CameraPose | None = None,
        radar_state: RadarState | None = None,
        radio_messages: tuple[str, ...] = (),
        radios_summary: str = "",
        weather_summary: str = "",
        wall_time_str: str = "",
        model_time_s: float | None = None,
        tactical_age_s: float | None = None,
    ) -> WorldSnapshot:
        """Append one normalized sample into the rolling ring and evaluate world_context_flow."""
        now = time.monotonic() if timestamp_s is None else float(timestamp_s)
        sample = TelemetrySample(
            timestamp_s=now,
            context=context,
            threat=threat,
            pitch_deg=pitch_deg,
            bank_deg=bank_deg,
            nearest_bandit_nm=nearest_bandit_nm,
            nearest_bandit_brg=nearest_bandit_brg,
            nearest_bandit_alt_ft=nearest_bandit_alt_ft,
            cockpit_alerts=cockpit_alerts,
        )
        with self._lock:
            self._ring = append_telemetry_sample(
                self._ring, sample, self._window_s, self._max_samples
            )
            ring = self._ring
        assessment, trend, world_text = world_context_flow(
            ring, context, threat, None, tactical_summary, cockpit_alerts
        )
        flight_text = format_flight_context(context, threat, tactical_summary)
        snap = WorldSnapshot(
            sim=context.sim,
            aircraft=context.aircraft,
            session=context.session,
            context=context,
            threat=threat,
            assessment=assessment,
            trend=trend,
            cockpit_alerts=cockpit_alerts,
            tactical_summary=tactical_summary,
            mission_brief=mission_brief,
            gaze_text=gaze_text,
            world_gaze=world_gaze,
            hostile_gaze=hostile_gaze,
            gazed_switch=gazed_switch,
            hostile_in_gaze=hostile_in_gaze,
            camera_pose=camera_pose,
            radar_state=radar_state or RadarState(),
            radio_messages=radio_messages,
            radios_summary=radios_summary,
            weather_summary=weather_summary,
            wall_time_str=wall_time_str or datetime.now().strftime("%H:%M:%S"),
            model_time_s=model_time_s,
            tactical_age_s=tactical_age_s,
            flight_text=flight_text,
            world_text=world_text,
        )
        with self._lock:
            self._latest = snap
        return snap

    def sample_dcs(
        self,
        profile: Path,
        *,
        allow_tactical_refresh: bool = False,
        sync_tactical: bool = False,
        now_s: float | None = None,
    ) -> WorldSnapshot | None:
        """Sample fresh DCS status, cached DCS-BIOS cockpit state, and tactical picture."""
        status = dcs_runtime.fresh_bridge_status(profile, 5.0)
        if not status or not status.get("aircraft") or not status.get("session"):
            return None
        ctx = parse_dcs_flight_state(status)
        base_threat = parse_dcs_threat_state(status)
        cockpit_alerts, threat = self.read_dcs_cockpit_state(profile, status, base_threat)
        alert_list = list(cockpit_alerts)
        threat, shot_alert = read_dcs_shot_threat(profile, status, threat)
        if shot_alert:
            alert_list.insert(0, shot_alert)
        raw_gear = status.get("flight.mechanical.gear.value", "")
        if raw_gear:
            with contextlib.suppress(ValueError):
                g_val = float(raw_gear)
                if (
                    math.isfinite(g_val)
                    and 0.05 < g_val < 0.95
                    and (ctx.airborne or "GEAR WARN" in alert_list)
                ):
                    alert_list.append(f"GEAR JAMMED/TRANSIT ({round(g_val * 100)}%)")
        cockpit_alerts = tuple(alert_list)
        tac_summary, m_brief, tac_age_s, b_nm, b_brg, b_alt = _parse_dcs_tactical_full(
            profile, status
        )
        if allow_tactical_refresh:
            if (
                sync_tactical
                and not tac_summary
                and status.get("phase") == "simulation"
                and status.get("paused") != "true"
                and status.get("multiplayer") != "true"
            ):
                with contextlib.suppress(DcsctlError, OSError, ValueError):
                    tactical.fetch_tactical_snapshot(profile)
                    tac_summary, m_brief, tac_age_s, b_nm, b_brg, b_alt = _parse_dcs_tactical_full(
                        profile, status
                    )
            self.maybe_refresh_tactical_async(profile, status)
        pitch_deg = _parse_optional_deg(status, "flight.self.Pitch")
        bank_deg = _parse_optional_deg(status, "flight.self.Bank")
        cam_pose = _parse_dcs_camera_pose(status)
        world_gaze = _parse_dcs_world_gaze(status)
        hostile_gaze = _parse_dcs_hostile_gaze(status)
        with self._lock:
            gazed_sw = self._gazed_switch
            srs_snap = self._srs_snapshot
        gaze_text = format_gaze_context(world_gaze, gazed_sw)
        hostile_gaze_text = (
            format_gaze_context(hostile_gaze, None).replace(
                "Looking at:", "Looking at (hostile air):", 1
            )
            if hostile_gaze
            else ""
        )
        if hostile_gaze_text and gaze_text:
            gaze_text = f"{hostile_gaze_text}\n{gaze_text}"
        elif hostile_gaze_text:
            gaze_text = hostile_gaze_text
        hostile_gaze_flag = bool(hostile_gaze) or any(c.coalition == "hostile" for c in world_gaze)
        radio_msgs = _parse_dcs_radio_messages(profile, status)
        radios_summary = _parse_dcs_radios(status, srs_snap)
        weather_summary = _parse_dcs_weather(status)
        bios_radar = self.read_dcs_bios_radar_info(profile, status)
        radar_state = _parse_dcs_radar_state(profile, status, bios_radar)
        model_t = _parse_float(status.get("model_time", ""))
        return self.record_sample(
            ctx,
            threat,
            timestamp_s=now_s,
            pitch_deg=pitch_deg,
            bank_deg=bank_deg,
            nearest_bandit_nm=b_nm,
            nearest_bandit_brg=b_brg,
            nearest_bandit_alt_ft=b_alt,
            tactical_summary=tac_summary,
            mission_brief=m_brief,
            cockpit_alerts=cockpit_alerts,
            gaze_text=gaze_text,
            world_gaze=world_gaze,
            hostile_gaze=hostile_gaze,
            gazed_switch=gazed_sw,
            hostile_in_gaze=hostile_gaze_flag,
            camera_pose=cam_pose,
            radar_state=radar_state,
            radio_messages=radio_msgs,
            radios_summary=radios_summary,
            weather_summary=weather_summary,
            wall_time_str=datetime.now().strftime("%H:%M:%S"),
            model_time_s=round(model_t, 1) if model_t is not None else None,
            tactical_age_s=tac_age_s,
        )

    def record_optional_sim(
        self,
        plugin: Any,
        ctx: FlightContext,
        threat: ThreatState,
        *,
        now_s: float | None = None,
    ) -> WorldSnapshot:
        """Record one live Falcon BMS or Nuclear Option sample into the shared rolling ring."""
        tac_summary = ""
        rwr_fn = getattr(plugin, "rwr_picture", None)
        if callable(rwr_fn):
            with contextlib.suppress(Exception):
                tac_summary = str(rwr_fn() or "")
        alerts = tuple(n for n in ctx.cockpit_notes if n.strip())[:8]
        return self.record_sample(
            ctx,
            threat,
            timestamp_s=now_s,
            tactical_summary=tac_summary,
            cockpit_alerts=alerts,
        )

    def sample_active(
        self,
        settings: ChatSettings,
        *,
        optional_live: tuple[Any, FlightContext, ThreatState] | None = None,
        allow_tactical_refresh: bool = False,
        sync_tactical: bool = False,
        now_s: float | None = None,
    ) -> WorldSnapshot | None:
        """Sample the currently active simulator across DCS, Falcon BMS, and Nuclear Option."""
        self.set_window_s(getattr(settings, "world_ring_window_s", DEFAULT_RING_WINDOW_S))
        dcs_dir = str(getattr(settings, "dcs_dir", "")).strip()
        enabled: tuple[SimId, ...] = getattr(settings, "enabled_sims", ("dcs",))
        if dcs_dir and "dcs" in enabled:
            snap = self.sample_dcs(
                Path(dcs_dir),
                allow_tactical_refresh=allow_tactical_refresh,
                sync_tactical=sync_tactical,
                now_s=now_s,
            )
            if snap is not None:
                return snap
        if optional_live is None:
            with self._lock:
                self._latest = None
            return None
        plugin, ctx, threat = optional_live
        return self.record_optional_sim(plugin, ctx, threat, now_s=now_s)


_ENGINE_LOCK = threading.Lock()
_ENGINE: WorldEngine | None = None


def get_world_engine() -> WorldEngine:
    """Return the process-wide shared Joker WorldEngine."""
    global _ENGINE  # noqa: PLW0603 - single process-wide rolling telemetry engine
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = WorldEngine()
        return _ENGINE


def reset_world_engine() -> None:
    """Reset the process-wide WorldEngine (used by tests and clean session restarts)."""
    global _ENGINE  # noqa: PLW0603 - single process-wide rolling telemetry engine
    with _ENGINE_LOCK:
        _ENGINE = None


def live_world_context(
    profile: Path,
    *,
    allow_tactical_refresh: bool = True,
) -> tuple[str, PhaseAssessment]:
    """Return enriched live DCS flight + rolling world-model context text and PhaseAssessment."""
    snap = get_world_engine().sample_dcs(profile, allow_tactical_refresh=allow_tactical_refresh)
    if snap is None:
        return "", PhaseAssessment()
    clock_parts = [f"wall {snap.wall_time_str or datetime.now().strftime('%H:%M:%S')}"]
    if snap.model_time_s is not None:
        clock_parts.append(f"sim {snap.model_time_s:.1f}s")
    if snap.tactical_age_s is not None:
        clock_parts.append(f"tac_age {snap.tactical_age_s:.1f}s")
    parts: list[str] = [f"Telemetry clock: {' | '.join(clock_parts)}"]
    if snap.mission_brief:
        parts.append(f"Mission brief: {snap.mission_brief}")
    parts.extend(p for p in (snap.flight_text, snap.world_text, snap.gaze_text) if p)
    radar_line = format_radar_state(snap.radar_state)
    if radar_line:
        parts.append(radar_line)
    if snap.radios_summary:
        parts.append(f"Radios: {snap.radios_summary}.")
    if snap.radio_messages:
        parts.append("Recent radio: " + " | ".join(snap.radio_messages[:3]))
    if snap.weather_summary:
        parts.append(f"Weather: {snap.weather_summary}.")
    return "\n".join(parts), snap.assessment


class GuidedCoachController:
    """Interactive click-to-proceed 3D switch coach boxing ONE switch at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session: CoachSession | None = None
        self._boxed_element: str = ""
        self._pending_notice: str = ""
        self._target_cursor: int = -1
        self._target_session: str = ""

    def active(self) -> CoachSession | None:
        with self._lock:
            return self._session

    def next_target_index(self, session: str) -> int:
        """Advance and return the per-session airborne target index for 'lock next target'."""
        with self._lock:
            if session != self._target_session:
                self._target_session = session
                self._target_cursor = 0
            else:
                self._target_cursor += 1
            return self._target_cursor

    def _clear_highlight(self, profile: Path | None, *, allow_highlight: bool, sim: str) -> None:
        if not allow_highlight or profile is None or sim != "dcs":
            return
        with contextlib.suppress(DcsctlError, OSError):
            st = dcs_runtime.bridge_status(profile)
            if st.get("phase") == "simulation" and st.get("multiplayer") != "true":
                highlight.clear_highlight(profile, _COACH_HIGHLIGHT_ID)

    def _box_step(
        self, profile: Path | None, coach: CoachSession, *, allow_highlight: bool = True
    ) -> str:
        if not allow_highlight or profile is None or coach.sim != "dcs":
            return ""
        self._clear_highlight(profile, allow_highlight=True, sim="dcs")
        if coach.completed or coach.current_index >= len(coach.steps):
            return ""
        step = coach.steps[coach.current_index]
        if not step.control_query:
            return ""
        return highlight.auto_box_control(
            profile, coach.aircraft, step.control_query, highlight_id=_COACH_HIGHLIGHT_ID
        )

    def _skip_satisfied_steps(self, profile: Path, coach: CoachSession) -> CoachSession:
        st = dcs_runtime.fresh_bridge_status(profile, 5.0)
        if st and (not coach.session or st.get("session") == coach.session):
            ctx: FlightContext | None = parse_dcs_flight_state(st)
        else:
            latest = get_world_engine().latest()
            ctx = (
                latest.context
                if (
                    latest is not None
                    and latest.sim == coach.sim
                    and bool(coach.session)
                    and latest.session == coach.session
                )
                else None
            )
        cur = coach
        while not cur.completed and cur.current_index < len(cur.steps):
            step = cur.steps[cur.current_index]
            bios_vals = (
                get_world_engine().read_dcs_bios_values(
                    profile, cur.aircraft, cur.session, (step.bios_field,)
                )
                if step.bios_field and cur.session
                else {}
            )
            if not check_coach_step_done(step, bios_vals, ctx):
                break
            cur = advance_coach_session(cur)
        return cur

    def start(  # noqa: PLR0913 - explicit coach/auto session params
        self,
        profile: Path | None,
        aircraft: str,
        procedure: str,
        session: str = "",
        *,
        mode: Literal["coach", "auto"] = "coach",
        sim: str = "dcs",
        allow_highlight: bool = True,
    ) -> str:
        coach = build_coach_session(aircraft, procedure, session, mode=mode, sim=sim)
        if coach is None:
            return (
                f"No guided clickable checklist for {aircraft!r} / {procedure!r}. "
                "Try aa_lock, lock_next_target, carrier_launch, or landing."
            )
        if mode == "coach" and sim == "dcs" and profile is not None:
            coach = self._skip_satisfied_steps(profile, coach)
        boxed = (
            self._box_step(profile, coach, allow_highlight=allow_highlight)
            if mode == "coach"
            else ""
        )
        with self._lock:
            self._session = None if coach.completed else coach
            self._boxed_element = boxed
            self._pending_notice = ""
        return format_coach_prompt(coach, boxed)

    def advance(self, profile: Path | None, *, allow_highlight: bool = True) -> str:
        with self._lock:
            cur = self._session
        if cur is None:
            return "No active guided coaching checklist."
        nxt = advance_coach_session(cur)
        boxed = self._box_step(profile, nxt, allow_highlight=allow_highlight)
        with self._lock:
            matched = self._session is cur
            should_clear = (not matched) and (self._session is None)
            if matched:
                self._session = None if nxt.completed else nxt
                self._boxed_element = boxed
        if not matched:
            if boxed and should_clear:
                self._clear_highlight(profile, allow_highlight=allow_highlight, sim=nxt.sim)
            return ""
        return format_coach_prompt(nxt, boxed)

    def advance_to(self, coach: CoachSession, index: int) -> None:
        """Persist step progress during auto-checklist execution so retries do not repeat steps."""
        with self._lock:
            if self._session is None or (
                self._session.procedure_id != coach.procedure_id
                or self._session.aircraft != coach.aircraft
                or self._session.sim != coach.sim
                or self._session.session != coach.session
            ):
                return
            nxt_idx = max(self._session.current_index, min(index, len(self._session.steps)))
            self._session = self._session.model_copy(
                update={"current_index": nxt_idx, "completed": nxt_idx >= len(self._session.steps)}
            )

    def cancel(self, profile: Path | None, *, allow_highlight: bool = True) -> str:
        with self._lock:
            prev_sim = self._session.sim if self._session is not None else "dcs"
            self._session = None
            self._boxed_element = ""
            self._pending_notice = ""
        self._clear_highlight(profile, allow_highlight=allow_highlight, sim=prev_sim)
        return "Guided coach cancelled."

    def status(self) -> str:
        with self._lock:
            cur = self._session
            boxed = self._boxed_element
        if cur is None:
            return "No active guided coaching checklist."
        return format_coach_prompt(cur, boxed)

    def poll_progress(
        self, profile: Path | None, context: FlightContext, *, allow_highlight: bool = True
    ) -> str:
        """Check live BIOS/flight state and auto-advance when the pilot flips the boxed switch."""
        with self._lock:
            cur = self._session
        if cur is None or cur.completed or cur.current_index >= len(cur.steps):
            return ""
        if (
            cur.sim != context.sim
            or (cur.session and context.session and cur.session != context.session)
            or (
                cur.aircraft
                and context.aircraft
                and cur.aircraft.strip().lower() != context.aircraft.strip().lower()
            )
        ):
            self.cancel(profile, allow_highlight=allow_highlight)
            return ""
        step = cur.steps[cur.current_index]
        bios_vals = (
            get_world_engine().read_dcs_bios_values(
                profile, cur.aircraft, context.session or cur.session, (step.bios_field,)
            )
            if step.bios_field and profile is not None
            else {}
        )
        if not check_coach_step_done(step, bios_vals, context):
            return ""
        nxt = advance_coach_session(cur)
        boxed = self._box_step(profile, nxt, allow_highlight=allow_highlight)
        msg = f"Confirmed {step.title}. {format_coach_prompt(nxt, boxed)}"
        with self._lock:
            matched = self._session is cur
            should_clear = (not matched) and (self._session is None)
            if matched:
                self._session = None if nxt.completed else nxt
                self._boxed_element = boxed
                self._pending_notice = msg
        if not matched:
            if boxed and should_clear:
                self._clear_highlight(profile, allow_highlight=allow_highlight, sim=nxt.sim)
            return ""
        return msg

    def pop_notification(self) -> str:
        with self._lock:
            msg = self._pending_notice
            self._pending_notice = ""
            return msg


_COACH_LOCK = threading.Lock()
_COACH: GuidedCoachController | None = None


def get_coach_controller() -> GuidedCoachController:
    """Return the process-wide shared GuidedCoachController."""
    global _COACH  # noqa: PLW0603 - single process-wide guided coaching controller
    with _COACH_LOCK:
        if _COACH is None:
            _COACH = GuidedCoachController()
        return _COACH


def reset_coach_controller() -> None:
    """Reset the process-wide GuidedCoachController (used by tests and clean restarts)."""
    global _COACH  # noqa: PLW0603 - single process-wide guided coaching controller
    with _COACH_LOCK:
        _COACH = None


def read_live_radar_state(profile: Path, status: dict[str, str] | None = None) -> RadarState:
    """Read fresh cross-module RadarState (Export.lua + indicators.txt + DCS-BIOS)."""
    st = status if status is not None else dcs_runtime.fresh_bridge_status(profile, 5.0)
    if not st:
        return RadarState()
    bios_radar = get_world_engine().read_dcs_bios_radar_info(profile, st)
    return _parse_dcs_radar_state(profile, st, bios_radar)


def _strip_aircraft_arg(raw: object, fallback: str, sim: str) -> str:
    ac = str(raw or "").split(" (", 1)[0].split(" [", 1)[0].strip() or fallback
    return dcs_tools.normalize_aircraft(ac) if (sim == "dcs" and ac) else ac


def handle_coach_tool(  # noqa: PLR0913 - explicit coach tool dispatch options
    profile: Path | None,
    arguments: dict[str, Any],
    *,
    aircraft: str = "",
    session: str = "",
    sim: str = "dcs",
    allow_highlight: bool = True,
) -> str:
    """Dispatch the LLM coach_procedure tool (list, start, next/skip, status, cancel)."""
    action = str(arguments.get("action", "start")).strip().lower()
    ctrl = get_coach_controller()
    if action in ("next", "skip"):
        return ctrl.advance(profile, allow_highlight=allow_highlight)
    if action == "cancel":
        return ctrl.cancel(profile, allow_highlight=allow_highlight)
    if action == "status":
        return ctrl.status()
    if action == "list":
        ac = _strip_aircraft_arg(arguments.get("aircraft", ""), aircraft, sim)
        if not ac and sim == "dcs" and profile is not None:
            st = dcs_runtime.fresh_bridge_status(profile, 5.0) or {}
            ac = st.get("aircraft", "").strip()
        procs = list_coach_procedures(ac, sim)
        if not procs:
            return f"No executable checklists registered for {ac!r} ({sim})."
        names = ", ".join(f"{p['procedure_id']} ({p['steps']} steps)" for p in procs)
        return f"Checklists for {ac}: {names}."
    if action != "start":
        raise ValueError(
            "coach_procedure action must be start, do_it, next, skip, status, cancel, or list."
        )
    proc = str(arguments.get("procedure", "")).strip()
    if not proc:
        raise ValueError("coach_procedure start requires a procedure string.")
    ac = (
        aircraft
        if (aircraft and session)
        else _strip_aircraft_arg(arguments.get("aircraft", ""), aircraft, sim)
    )
    sess = session
    if not ac and sim == "dcs" and profile is not None:
        st = dcs_runtime.fresh_bridge_status(profile, 5.0) or {}
        ac = st.get("aircraft", "").strip()
        sess = sess or st.get("session", "").strip()
    return ctrl.start(
        profile, ac, proc, sess, mode="coach", sim=sim, allow_highlight=allow_highlight
    )
