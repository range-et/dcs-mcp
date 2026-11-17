# SPDX-License-Identifier: GPL-3.0-or-later
"""DCS process lifecycle, the bridge hook, screenshots, and DCS-BIOS telemetry (exploration).

Boundaries: DCS is started through its own executable with the documented ``--no-launcher``
switch, closed through the bridge hook's ``quit`` request (``Sim.exitProcess``) or a
``WM_CLOSE`` to a process this module started. Nothing here kills, injects into, or reads
the memory of a DCS process, and nothing here touches a DCS process it did not start.
"""

import json
import math
import shutil
import socket
import struct
import subprocess
import sys
import time
from collections.abc import Callable
from importlib import resources
from pathlib import Path

from dcsctl.core.dcsbios import ACFT_NAME, ALT_MSL_FT, HDG_DEG, ExportMemory, StreamDecoder
from dcsctl.core.errors import InvalidInputError, IoError, NotFoundError, UnsupportedPlatformError
from dcsctl.core.lifecycle import LogState, Phase, parse_bridge_status, parse_dcs_log
from dcsctl.core.models import StrictModel

HOOK_NAME = "dcsctl-hook.lua"
HOOK_MARKER = "-- dcsctl bridge hook"
BIOS_GROUP, BIOS_PORT, BIOS_TCP_PORT = "239.255.50.10", 5010, 7778
POWERSHELL = "powershell.exe"


class DcsInstall(StrictModel):
    path: str
    executable: str
    version: str | None
    modules: tuple[str, ...]


class DcsProcess(StrictModel):
    pid: int
    command_line: str


def find_install() -> DcsInstall:  # pragma: no cover - live OS boundary
    """The standalone install recorded by the DCS installer in the current user's registry."""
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
        "Get-CimInstance Win32_Process -Filter \"Name='DCS.exe'\" | "
        "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
    )
    out = subprocess.run(  # noqa: S603 - fixed argument list, no user input
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    ).stdout.strip()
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
    """Copy the hook into ``Scripts/Hooks``; back up any foreign file of the same name first."""
    hooks = dcs_dir / "Scripts" / "Hooks"
    target = hooks / HOOK_NAME
    notes: list[str] = []
    hooks.mkdir(parents=True, exist_ok=True)
    if target.exists() and HOOK_MARKER not in target.read_text(encoding="utf-8", errors="replace"):
        backup = dcs_dir / "dcsctl" / "backup" / f"{HOOK_NAME}.{int(time.time())}.bak"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)
        notes.append(f"backed up foreign {target} to {backup}")
    target.write_text(_hook_source(), encoding="utf-8")
    notes.append(f"installed {target}")
    return notes


def uninstall_bridge(dcs_dir: Path) -> list[str]:
    """Remove only our hook and its runtime files; leave everything else in place."""
    target = dcs_dir / "Scripts" / "Hooks" / HOOK_NAME
    notes: list[str] = []
    if target.exists():
        if HOOK_MARKER not in target.read_text(encoding="utf-8", errors="replace"):
            raise InvalidInputError(f"{target} is not a dcsctl hook; leaving it alone.")
        target.unlink()
        notes.append(f"removed {target}")
    for name in ("status.txt", "status.txt.tmp", "request.txt"):
        (dcs_dir / "dcsctl" / name).unlink(missing_ok=True)
    return notes


def send_request(dcs_dir: Path, line: str) -> None:
    folder = dcs_dir / "dcsctl"
    folder.mkdir(exist_ok=True)
    tmp = folder / "request.txt.tmp"
    tmp.write_text(line + "\n", encoding="utf-8")
    tmp.replace(folder / "request.txt")


def bridge_status(dcs_dir: Path) -> dict[str, str]:
    try:
        return parse_bridge_status((dcs_dir / "dcsctl" / "status.txt").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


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


def read_dcsbios(seconds: float, transport: str = "udp") -> tuple[ExportMemory, int]:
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
            mreq = struct.pack("=4s4s", socket.inet_aton(BIOS_GROUP), socket.inet_aton("127.0.0.1"))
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
                memory.apply(frame)
                frames += 1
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


class SessionLimits(StrictModel):
    hold: float = 20.0  # seconds to stay in the unpaused mission
    mission_timeout: float = 600.0
    exit_timeout: float = 120.0


def run_session(  # noqa: PLR0915 - one linear, bounded script; splitting hides the order
    install: DcsInstall,
    dcs_dir: Path,
    mission: Path,
    shots: Path | None,
    limits: SessionLimits,
) -> list[SessionEvent]:
    """Start DCS straight into one SP mission, unpause, observe, and quit. Always cleans up."""
    start = time.monotonic()
    events: list[SessionEvent] = []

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
        # No DCS ran before launch, so every DCS.exe now belongs to this session (DCS may
        # relaunch itself under a new PID).
        send_request(dcs_dir, "quit")
        note("quit requested")
        if not wait_for(lambda: not running_dcs(), limits.exit_timeout):
            for proc in running_dcs():
                request_window_close(proc.pid)
                note("WM_CLOSE sent", f"pid {proc.pid}")
            if not wait_for(lambda: not running_dcs(), limits.exit_timeout):
                note("still running", "left for the user; not force-killed")
        if not running_dcs():
            note("exited", f"log phase {log_state(dcs_dir).phase}")
