# SPDX-License-Identifier: GPL-3.0-or-later
"""DCS process lifecycle, the bridge hook, screenshots, and DCS-BIOS telemetry (exploration).

Boundaries: DCS is started through its own executable with the documented ``--no-launcher``
switch, closed through the bridge hook's ``quit`` request (``Sim.exitProcess``) or a
``WM_CLOSE`` to a process this module started. Nothing here kills, injects into, or reads
the memory of a DCS process, and nothing here touches a DCS process it did not start.
"""

import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
import importlib
from importlib import resources
from pathlib import Path

from pydantic import Field

from dcsctl.core.dcsbios import ACFT_NAME, ALT_MSL_FT, HDG_DEG, ExportMemory, StreamDecoder
from dcsctl.core.errors import (
    DcsctlError,
    InvalidInputError,
    IoError,
    NotFoundError,
    UnsupportedPlatformError,
)
from dcsctl.core.lifecycle import LogState, Phase, parse_bridge_status, parse_dcs_log
from dcsctl.core.models import StrictModel

HOOK_NAME = "dcsctl-hook.lua"
HOOK_MARKER = "-- dcsctl bridge hook"
BIOS_GROUP, BIOS_PORT, BIOS_TCP_PORT = "239.255.50.10", 5010, 7778
POWERSHELL = "powershell.exe"
MISSION_PRESETS = {
    "f15c-syria": "F-15C/Missions/QuickStart/F-15C - Syria - Free Flight.miz",
    "p51d-caucasus": "P-51D/Missions/QuickStart/Caucasus P-51D Free Flight over Poti.miz",
    "f14b-syria": "F14/Missions/QuickStart/F-14B_IA_Syria_Free Flight.miz",
}


def preset_mission(install: "DcsInstall", name: str) -> Path:
    if name not in MISSION_PRESETS:
        raise InvalidInputError("Unknown mission preset.")
    path = Path(install.path) / "Mods" / "aircraft" / MISSION_PRESETS[name]
    if not path.is_file():
        raise NotFoundError("Preset mission is not installed; use an explicit --mission path.")
    return path


class DcsInstall(StrictModel):
    path: str
    executable: str
    version: str | None
    modules: tuple[str, ...]


class DcsProcess(StrictModel):
    pid: int
    command_line: str


def find_install() -> DcsInstall:  # pragma: no cover - live OS boundary
    """Resolve DCS install from DCS_INSTALL_DIR env var or standalone Windows registry."""
    env_dir = os.environ.get("DCS_INSTALL_DIR", "").strip()
    if env_dir:
        return describe_install(Path(env_dir))
    # Both branches sit under a platform check so mypy accepts either platform.
    if sys.platform == "win32":
        import winreg  # noqa: PLC0415

        try:
            key_path = r"Software\Eagle Dynamics\DCS World"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                root = Path(str(winreg.QueryValueEx(key, "Path")[0]))
        except OSError as exc:
            raise NotFoundError("No standalone DCS World install in the registry.") from exc
        return describe_install(root)
    else:
        raise UnsupportedPlatformError(
            f"DCS install discovery requires Windows; this is {sys.platform}."
        )


def describe_install(root: Path) -> DcsInstall:
    exe = next(
        (p for p in (root / "bin-mt" / "DCS.exe", root / "bin" / "DCS.exe") if p.is_file()), None
    )
    if exe is None:
        raise NotFoundError(f"No DCS.exe under {root}.")
    version: str | None = None
    modules: tuple[str, ...] = ()
    try:
        cfg = json.loads((root / "autoupdate.cfg").read_text(encoding="utf-8"))
        version = str(cfg.get("version")) if cfg.get("version") else None
        modules = tuple(str(m) for m in cfg.get("modules", []))
    except (OSError, ValueError):
        pass
    return DcsInstall(path=str(root), executable=str(exe), version=version, modules=modules)


def running_dcs() -> tuple[DcsProcess, ...]:  # pragma: no cover - live OS boundary
    """Every running ``DCS.exe`` with its command line (read-only, via CIM)."""
    script = (
        "$ErrorActionPreference='Stop'; Get-CimInstance Win32_Process -Filter \"Name='DCS.exe'\" | "
        "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
    )
    result = subprocess.run(  # noqa: S603 - fixed argument list, no user input
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise IoError("Cannot establish whether DCS is running; configuration writes refused.")
    out = result.stdout.strip()
    if not out:
        return ()
    rows = json.loads(out)
    rows = rows if isinstance(rows, list) else [rows]
    return tuple(
        DcsProcess(pid=int(r["ProcessId"]), command_line=str(r.get("CommandLine") or ""))
        for r in rows
    )


def launch_args(install: DcsInstall, mission: Path | None) -> list[str]:
    """``DCS.exe --no-launcher [mission.miz]``; a positional .miz loads it in single player.

    Observed on 2.9.30.28738: the mission loads right after GUI init, skipping the menu,
    and stops at the briefing screen (paused). Neither behaviour is documented by ED.
    """
    args = [install.executable, "--no-launcher"]
    if mission is not None:
        if mission.suffix.casefold() != ".miz" or not mission.is_file():
            raise InvalidInputError(f"Not a .miz file: {mission}")
        args.append(str(mission.resolve()))
    return args


def launch(install: DcsInstall, mission: Path | None) -> int:  # pragma: no cover - live OS boundary
    """Start DCS detached from this process. The caller owns the returned PID."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    args = launch_args(install, mission)
    proc = subprocess.Popen(  # noqa: S603 - our own discovered executable, validated mission
        args, cwd=Path(install.executable).parent, creationflags=flags, close_fds=True
    )
    return proc.pid


def request_window_close(pid: int) -> None:  # pragma: no cover - live OS boundary
    """Ask one process (one we started) to close its main window; never force-terminates."""
    subprocess.run(  # noqa: S603 - fixed script, integer PID
        [
            POWERSHELL,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"$p=Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue;"
            "if($p){[void]$p.CloseMainWindow()}",
        ],
        capture_output=True,
        timeout=30,
        check=False,
    )


def log_state(dcs_dir: Path) -> LogState:
    try:
        text = (dcs_dir / "Logs" / "dcs.log").read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return LogState(phase=Phase.NOT_STARTED)
    return parse_dcs_log(text.splitlines())


# --- bridge hook -------------------------------------------------------------------------


def _hook_source() -> str:
    return resources.files("dcsctl").joinpath("lua", HOOK_NAME).read_text(encoding="utf-8")


def install_bridge(dcs_dir: Path) -> list[str]:
    from dcsctl.adapters.hook_install import change  # noqa: PLC0415

    return change(dcs_dir, _hook_source().encode("utf-8"))


def uninstall_bridge(dcs_dir: Path) -> list[str]:
    from dcsctl.adapters.hook_install import change  # noqa: PLC0415

    return change(dcs_dir, None)


def send_request(dcs_dir: Path, line: str, *, expected_session: str | None = None) -> int:
    if not re.fullmatch(
        r"(?:pause|unpause|quit|navlights|tactical|gear (?:up|down)|"
        r"shot [A-Za-z0-9_-]{1,40}|load [A-Za-z0-9_-]{1,40}|"
        r"view [0-9]{1,4}|radio [0-9]{3}(?:,[0-9]{3}){0,5}|"
        r"tune [0-9]{1,3},[0-9]{7,10},[01]|"
        r"highlight [1-9][0-9]?_[A-Za-z0-9_-]{1,64}|unhighlight [1-9][0-9]?|"
        r"catalog [A-Za-z0-9_-]{1,30}|bind [A-Za-z0-9_.-]{1,160}|"
        r"spawn [A-Za-z0-9_.-]{1,40},(?:hostile|friendly),[0-9]{3,6}(?:,(?:hot|cold))?|"
        r"axis axis_[A-Za-z0-9_.-]{1,160}_-?[0-9.]{1,15}|jester [0-9]{5}_[0-9.-]{1,15}|"
        r"step [0-9.]{1,7}_(?:axis_[A-Za-z0-9_.-]{1,30}:-?[0-9.]{1,15}"
        r"(?:,axis_[A-Za-z0-9_.-]{1,30}:-?[0-9.]{1,15}){0,3})?)",
        line,
    ):
        raise InvalidInputError("Unknown supplementary hook request.")
    folder = dcs_dir / "dcsctl"
    status = bridge_status(dcs_dir)
    if not status and (folder / "status.txt.tmp").exists():
        time.sleep(0.05)
        status = bridge_status(dcs_dir)
    if status.get("protocol") != "1" or not re.fullmatch(
        r"[A-Za-z0-9-]+", status.get("session", "")
    ):
        raise InvalidInputError("No compatible live hook; reinstall the hook with DCS closed.")
    if time.time() - status_mtime_ns(dcs_dir) / 1e9 > 5:
        raise InvalidInputError("Supplementary hook status is stale.")
    if expected_session is not None and status["session"] != expected_session:
        raise InvalidInputError("The aircraft session changed before sending the command.")
    try:
        sequence = int(status["request_seq"]) + 1
        issued = float(status["real_time"])
    except (KeyError, ValueError) as exc:
        raise InvalidInputError("Malformed hook status.") from exc
    if not math.isfinite(issued) or issued < 0 or not 0 < sequence <= 2147483647:
        raise InvalidInputError("Malformed hook sequence or clock.")
    wire = f"1 {status['session']} {sequence} {issued:.3f} {line}\n"
    if len(wire) > 256:
        raise InvalidInputError("Supplementary hook request exceeds 256 bytes.")
    tmp = folder / "request.txt.tmp"
    tmp.write_bytes(wire.encode("ascii"))  # protocol uses LF on Windows too
    tmp.replace(folder / "request.txt")
    return sequence


def status_mtime_ns(dcs_dir: Path) -> int:
    """The Lua remove/rename publication gap also affects stat, not just reading."""
    for attempt in range(8):
        try:
            return (dcs_dir / "dcsctl/status.txt").stat().st_mtime_ns
        except (FileNotFoundError, PermissionError):
            if attempt < 7:
                time.sleep(0.025)
    raise InvalidInputError("Simulator status timestamp unavailable after publication retries.")


def bridge_status(dcs_dir: Path) -> dict[str, str]:
    # Lua publishes via remove/rename. Windows can briefly deny the read during that
    # handoff; retry observation only, never the command that caused the status update.
    for attempt in range(8):
        try:
            return parse_bridge_status(
                (dcs_dir / "dcsctl" / "status.txt").read_text(encoding="utf-8")
            )
        except (FileNotFoundError, PermissionError):
            if attempt < 7:
                time.sleep(0.025)
    return {}


def fresh_bridge_status(
    profile: Path,
    max_age_s: float = 3.0,
    *,
    now: float | None = None,
) -> dict[str, str] | None:
    """Return parsed bridge status if fresher than ``max_age_s``, else None."""
    try:
        ts = time.time() if now is None else now
        if ts - status_mtime_ns(profile) / 1e9 > max_age_s:
            return None
        status = bridge_status(profile)
    except (DcsctlError, OSError, ValueError):
        return None
    return status or None


@contextmanager
def _action_lock(dcs_dir: Path, *, wait_s: float = 0.0) -> Iterator[None]:
    folder = dcs_dir / "dcsctl"
    if folder.resolve() != dcs_dir.resolve() / "dcsctl":
        raise InvalidInputError("Linked action directories are refused.")
    folder.mkdir(exist_ok=True)
    path = folder / "action.lock"
    if path.is_symlink() or path.is_junction():
        raise InvalidInputError("Linked action locks are refused.")
    with path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        module = importlib.import_module("msvcrt" if sys.platform == "win32" else "fcntl")
        deadline = (time.monotonic() + float(wait_s)) if wait_s > 0 else 0.0
        while True:
            try:
                if sys.platform == "win32":
                    module.locking(handle.fileno(), module.LK_NBLCK, 1)
                else:
                    module.flock(handle.fileno(), module.LOCK_EX | module.LOCK_NB)
                break
            except OSError as exc:
                if wait_s <= 0 or time.monotonic() >= deadline:
                    raise IoError("Another cockpit action is active; no action sent.") from exc
                time.sleep(0.04)
        yield  # Closing releases the OS lock, including on exceptions or process exit.


def send_locked_request(
    dcs_dir: Path,
    line: str,
    *,
    expected_session: str | None = None,
    wait_timeout: float = 0.0,
    wait_interval: float = 0.1,
) -> tuple[int, dict[str, str]]:
    """Serialize ``send_request`` (and optional ack wait) under ``_action_lock``."""
    with _action_lock(dcs_dir, wait_s=1.8):
        seq = (
            send_request(dcs_dir, line)
            if expected_session is None
            else send_request(dcs_dir, line, expected_session=expected_session)
        )
        if wait_timeout <= 0.0:
            return seq, {}
        matched: dict[str, str] = {}

        def _acked() -> bool:
            st = bridge_status(dcs_dir)
            if expected_session is not None and st.get("session") != expected_session:
                return False
            raw = st.get("request_seq", "0")
            if raw.isdigit() and int(raw) >= seq:
                matched.clear()
                matched.update(st)
                return True
            return False

        ready = wait_for(_acked, timeout=wait_timeout, interval=wait_interval)
        return seq, (matched or bridge_status(dcs_dir)) if ready else {}


def stage_and_load_mission(
    dcs_dir: Path,
    mission: Path,
    *,
    stage_name: str = "active",
    timeout: float = 120.0,
) -> dict[str, str]:
    """Copy a .miz into ``dcsctl/stage`` and ask the live single-player hook to hot-load it."""
    if mission.suffix.casefold() != ".miz" or not mission.is_file():
        raise InvalidInputError(f"Not a .miz file: {mission}")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", stage_name):
        raise InvalidInputError(f"Invalid stage name: {stage_name!r}")
    stage_dir = dcs_dir / "dcsctl" / "stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    tmp = stage_dir / f"{stage_name}.miz.tmp"
    dest = stage_dir / f"{stage_name}.miz"
    try:
        shutil.copy2(mission, tmp)
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    before: dict[str, str] = {}
    old_session = ""
    for _ in range(3):
        before = bridge_status(dcs_dir)
        old_session = before.get("session", "")
        if old_session:
            break
        time.sleep(0.05)
    prev_marker = (before.get("seq", ""), before.get("real_time", ""), before.get("last", ""))
    with _action_lock(dcs_dir):
        seq = send_request(dcs_dir, f"load {stage_name}", expected_session=old_session or None)
    req_path = dcs_dir / "dcsctl" / "request.txt"

    def _loaded() -> bool:
        st = bridge_status(dcs_dir)
        last = st.get("last", "")
        raw_seq = st.get("request_seq", "0")
        req_seq = int(raw_seq) if raw_seq.isdigit() else 0
        cur_marker = (st.get("seq", ""), st.get("real_time", ""), last)
        if (req_seq >= seq and last.startswith("rejected:")) or (
            not req_path.exists()
            and cur_marker != prev_marker
            and last == "rejected: invalid, replayed or expired request"
        ):
            raise IoError(f"Hot-load mission rejected: {last}")
        return (
            st.get("phase") == "simulation"
            and bool(st.get("aircraft"))
            and st.get("session", "") != old_session
        )

    if not wait_for(_loaded, timeout, 1.0):
        raise IoError(f"Hot-load mission timed out after {timeout:.0f}s.")
    return bridge_status(dcs_dir)


# --- observation -------------------------------------------------------------------------


def game_screenshot(dcs_dir: Path, name: str, dest: Path, timeout: float = 20) -> Path:
    """Ask the bridge for a game-render screenshot (``Sim.makeScreenShot``) and copy it.

    Only DCS's own render is captured, never the desktop or other windows. The hook ticks
    at the menu and in a mission, not while a mission loads.
    """
    folder = dcs_dir / "ScreenShots"
    before = {p.name for p in folder.iterdir()} if folder.is_dir() else set()
    send_request(dcs_dir, f"shot {name}")

    def new_files() -> list[Path]:
        if not folder.is_dir():
            return []
        return [p for p in folder.iterdir() if p.name not in before and p.is_file()]

    if not wait_for(lambda: bool(new_files()), timeout, 1):
        raise IoError(f"No game screenshot appeared in {folder} within {timeout:.0f}s.")
    time.sleep(1)  # let DCS finish writing the file
    source = max(new_files(), key=lambda p: p.stat().st_mtime)
    dest.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy2(source, dest / f"{name}{source.suffix}"))


def read_dcsbios(
    seconds: float,
    transport: str = "udp",
    stop_when: Callable[[ExportMemory], bool] | None = None,
) -> tuple[ExportMemory, int]:
    """Read the DCS-BIOS export for a bounded time; returns memory and frames applied.

    ``udp`` joins the fork's default multicast group; ``tcp`` connects to its local
    TCP server (BIOSConfig.lua defaults). Only complete, validated frames are applied.
    An empty read does not prove that DCS is paused; unread fields remain unavailable.
    """
    if not math.isfinite(seconds) or not 0 < seconds <= 60:
        raise InvalidInputError("DCS-BIOS read duration must be finite and in (0, 60] seconds.")
    if transport not in ("tcp", "udp"):
        raise InvalidInputError("DCS-BIOS transport must be tcp or udp.")
    memory = ExportMemory()
    frames = 0
    decoder = StreamDecoder()
    deadline = time.monotonic() + seconds
    if transport == "tcp":
        sock = socket.create_connection(("127.0.0.1", BIOS_TCP_PORT), timeout=min(5, seconds))
    else:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        if transport != "tcp":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", BIOS_PORT))
            # DCS-BIOS's installed UDPSender uses the OS multicast route, not an
            # explicitly selected loopback interface. Match that route here.
            mreq = struct.pack("=4sI", socket.inet_aton(BIOS_GROUP), socket.INADDR_ANY)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(min(0.5, remaining))
            try:
                data = sock.recv(65535)
            except TimeoutError:
                continue
            if not data and transport == "tcp":
                break  # EOF: do not spin until the deadline or publish a partial frame.
            for frame in decoder.feed(data):
                memory.apply(frame, received_at=time.monotonic())
                frames += 1
                if stop_when is not None and stop_when(memory):
                    return memory, frames
    finally:
        sock.close()
    return memory, frames


# --- bounded session ---------------------------------------------------------------------


def wait_for(check: Callable[[], bool], timeout: float, interval: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(interval)
    return check()


class SessionEvent(StrictModel):
    t: float  # seconds since the session started
    event: str
    detail: str = ""
    utc: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class SessionLimits(StrictModel):
    hold: float = Field(default=20.0, ge=0, le=600, allow_inf_nan=False)
    mission_timeout: float = Field(default=600.0, gt=0, le=1800, allow_inf_nan=False)
    exit_timeout: float = Field(default=120.0, gt=0, le=300, allow_inf_nan=False)
    unpause: bool = True


def run_session(
    install: DcsInstall,
    dcs_dir: Path,
    mission: Path,
    shots: Path | None,
    limits: SessionLimits,
) -> list[SessionEvent]:
    events: list[SessionEvent] = []
    try:
        return _run_session(install, dcs_dir, mission, shots, limits, events=events)
    except DcsctlError as exc:
        exc.details = (*exc.details, *(event.model_dump_json() for event in events))
        raise
    except OSError as exc:
        raise IoError(str(exc), [event.model_dump_json() for event in events]) from exc


def _run_session(  # noqa: PLR0912, PLR0913, PLR0915 - bounded lifecycle including cleanup
    install: DcsInstall,
    dcs_dir: Path,
    mission: Path,
    shots: Path | None,
    limits: SessionLimits,
    *,
    events: list[SessionEvent],
) -> list[SessionEvent]:
    """Start DCS straight into one SP mission, unpause, observe, and quit. Always cleans up."""
    start = time.monotonic()

    def note(event: str, detail: str = "") -> None:
        events.append(
            SessionEvent(t=round(time.monotonic() - start, 1), event=event, detail=detail)
        )

    def shot(name: str) -> None:
        if shots is not None:
            try:
                note("screenshot", str(game_screenshot(dcs_dir, name, shots)))
            except IoError as exc:
                note("screenshot failed", exc.message)

    def model_time() -> float:
        try:
            return float(bridge_status(dcs_dir).get("model_time", "0"))
        except ValueError:
            return 0.0

    if running_dcs():
        raise InvalidInputError("DCS is already running; refusing to start a second session.")
    if not (dcs_dir / "Scripts" / "Hooks" / HOOK_NAME).is_file():
        raise NotFoundError("Bridge hook not installed; run `dcsctl bridge install` first.")
    (dcs_dir / "dcsctl" / "status.txt").unlink(missing_ok=True)
    (dcs_dir / "dcsctl" / "request.txt").unlink(missing_ok=True)
    pid = launch(install, mission)
    note("launched", " ".join(launch_args(install, mission)) + f" (pid {pid})")
    try:
        if not wait_for(
            lambda: log_state(dcs_dir).phase in (Phase.LOADING, Phase.IN_MISSION),
            limits.mission_timeout,
        ):
            note("timeout", f"mission load not seen; log phase {log_state(dcs_dir).phase}")
            return events
        ls = log_state(dcs_dir)
        note("loading", f"logged_in={ls.logged_in} mission={ls.mission_path}")
        if not wait_for(
            lambda: log_state(dcs_dir).phase is Phase.IN_MISSION, limits.mission_timeout
        ):
            note("timeout", f"mission not entered; log phase {log_state(dcs_dir).phase}")
            return events
        ls = log_state(dcs_dir)
        note("briefing", f"aircraft={ls.player_aircraft} bridge={bridge_status(dcs_dir)}")
        shot("1-briefing")
        if not limits.unpause:
            note("left paused", "observation-only session")
            return events
        send_request(dcs_dir, "unpause")
        if not wait_for(lambda: model_time() > 0, 30, 1):
            note("still paused", str(bridge_status(dcs_dir)))
            return events
        note("flying", f"model_time={model_time()}")
        time.sleep(min(limits.hold, 5))
        shot("2-flying")
        for transport in ("tcp", "udp"):
            try:
                memory, frames = read_dcsbios(3, transport)
            except OSError as exc:
                note(f"dcs-bios {transport} failed", str(exc))
                continue
            note(
                f"dcs-bios {transport}",
                f"frames={frames} acft={memory.string(ACFT_NAME)!r} "
                f"alt_ft={memory.u16(ALT_MSL_FT)} hdg={memory.u16(HDG_DEG, 0x01FF)}",
            )
        note("bridge status", json.dumps(bridge_status(dcs_dir), sort_keys=True))
        time.sleep(max(0.0, limits.hold - 11))
        return events
    finally:
        # Never infer ownership of a new PID merely because no DCS ran before launch.
        # A restarted executable needs explicit ownership evidence in a later version.
        def owned_running() -> bool:
            return any(proc.pid == pid for proc in running_dcs())

        if owned_running():
            try:
                send_request(dcs_dir, "quit")
                note("quit requested")
            except (DcsctlError, OSError) as exc:
                note("quit unavailable", str(exc))
        if not wait_for(lambda: not owned_running(), limits.exit_timeout):
            request_window_close(pid)
            note("WM_CLOSE sent", f"pid {pid}")
            if not wait_for(lambda: not owned_running(), limits.exit_timeout):
                note("still running", "left for the user; not force-killed")
        if not owned_running():
            note("exited", f"log phase {log_state(dcs_dir).phase}")
