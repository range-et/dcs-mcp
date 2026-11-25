# SPDX-License-Identifier: GPL-3.0-or-later
"""Public mission tools shared by terminal, MCP and the model agent. No flight script."""

import json
import threading
import time
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_runtime as runtime
from dcsctl.adapters import dcs_tools, flight_observation, flight_step, mission_catalog
from dcsctl.adapters.actions import _action_lock
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.transactions import _atomic
from dcsctl.core import mission as contracts
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.models import StrictModel

TOOLS: dict[str, tuple[type[StrictModel], str]] = {
    "mission_start": (
        contracts.MissionStart,
        "Start the specified .miz in DCS; wait for cockpit, initially paused.",
    ),
    "mission_briefing": (
        contracts.MissionStart,
        "Read the mission briefing and player route, without executing Lua.",
    ),
    "mission_stop": (
        contracts.MissionEmpty,
        "Gracefully shut down the DCS process started through these tools.",
    ),
    "mission_pause": (
        contracts.MissionPause,
        "Pause or resume this single-player mission; pause does not advance flight.",
    ),
    "flight_observe": (
        contracts.MissionEmpty,
        "Read fresh ownship state, engines, controls, navigation and route.",
    ),
    "search_commands": (
        contracts.CommandSearch,
        "Discover current aircraft command IDs, argument schemas and availability.",
    ),
    "execute_command": (
        contracts.MissionCommand,
        "Execute one discovered command with its aircraft/session. No automatic retry.",
    ),
    "observe_after": (
        contracts.MissionWait,
        "Wait bounded real seconds, then observe; no flight controls are changed.",
    ),
    "flight_step": (
        contracts.FlightStep,
        "Apply up to four discovered axes simultaneously, advance 0-10 simulator seconds, "
        "then pause and observe. Controls persist. "
        "Explicit stepped simulation, not real-time flight.",
    ),
    "finish": (
        contracts.MissionFinish,
        "End the agent run with a stated outcome. The harness verifies evidence separately.",
    ),
}


def schemas() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": model.model_json_schema(),
            },
        }
        for name, (model, desc) in TOOLS.items()
    ]


class MissionTools:
    def __init__(self, store: ChatStore, stop: threading.Event | None = None) -> None:
        self.store = store
        self.stop = stop if stop is not None else threading.Event()
        self.owner_path = store.path.parent / "mission-owner.json"
        self._owner: dict[str, Any] | None = None

    @property
    def profile(self) -> Path:
        value = self.store.settings().dcs_dir
        if not value:
            raise InvalidInputError("Configure a DCS profile first.")
        return Path(value)

    def _permission(self) -> None:
        if not self.store.settings().commands_enabled or self.stop.is_set():
            raise InvalidInputError("Mission commands are disabled or cancelled.")

    def start(self, mission: str) -> dict[str, Any]:
        self._permission()
        path = Path(mission).resolve()
        briefing = mission_catalog.briefing(path)
        if runtime.running_dcs():
            raise InvalidInputError(
                "DCS already running; stop the owned mission before starting another."
            )
        if not (self.profile / "Scripts/Hooks" / runtime.HOOK_NAME).is_file():
            raise InvalidInputError("Install the current bridge while DCS is closed.")
        install = runtime.find_install()
        started = time.time()
        pid = runtime.launch(install, path)
        self._owner = {"pid": pid, "mission": str(path)}
        try:
            self._owner.update(started=started, sha256=briefing["sha256"], briefing=briefing)
            with _action_lock(self.store.path.parent):
                _atomic(self.owner_path, json.dumps(self._owner).encode("utf-8"))
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                if self.stop.wait(1):
                    raise InterruptedError("Mission loading cancelled.")
                status = runtime.bridge_status(self.profile)
                if (
                    status.get("phase") == "simulation"
                    and status.get("aircraft")
                    and runtime.status_mtime_ns(self.profile) / 1e9 >= started
                ):
                    return {"status": "cockpit_loaded", "simulator": status, "briefing": briefing}
            raise InvalidInputError("Mission load timed out.")
        except BaseException:
            self.close()
            raise

    def close(self) -> dict[str, Any]:
        # Cleanup remains permitted after cancellation; only the owned process is touched.
        if self._owner is None and not self.owner_path.exists():
            return {"status": "no_owned_mission"}
        owner = self._owner
        if owner is None:
            owner = json.loads(self.owner_path.read_text(encoding="utf-8"))

        def owned() -> bool:
            return any(
                p.pid == owner["pid"] and owner["mission"].casefold() in p.command_line.casefold()
                for p in runtime.running_dcs()
            )

        if owned():
            try:
                runtime.send_request(self.profile, "quit")
            except (OSError, InvalidInputError):
                runtime.request_window_close(owner["pid"])
            if not runtime.wait_for(lambda: not owned(), 90, 1):
                runtime.request_window_close(owner["pid"])
                if not runtime.wait_for(lambda: not owned(), 30, 1):
                    raise InvalidInputError("Owned DCS process did not close gracefully.")
        # Other clients can replace this record while we wait for our process to exit.
        # Serialize comparison/removal with publication, and never remove their record.
        status = "closed"
        with _action_lock(self.store.path.parent):
            if self.owner_path.exists():
                try:
                    same_owner = json.loads(self.owner_path.read_bytes()) == owner
                except ValueError:
                    same_owner = False
                if same_owner:
                    self.owner_path.unlink()
                else:
                    status = "ownership_changed"
        self._owner = None
        return {"status": status, "pid": owner["pid"]}

    def pause(self, paused: bool) -> dict[str, Any]:
        self._permission()
        state = dcs_tools.identity(self.profile)
        command = "pause" if paused else "unpause"
        from dcsctl.adapters.actions import _action_lock  # noqa: PLC0415
        from dcsctl.adapters.native_commands import _wait  # noqa: PLC0415

        with _action_lock(self.profile):
            sequence = runtime.send_request(
                self.profile, command, expected_session=state["session"]
            )
            result = _wait(
                self.profile, state["session"], sequence, command + " accepted", self.stop
            )
        return {"result": result, "paused": paused}

    def observe(self) -> dict[str, Any]:
        return self._route(flight_observation.snapshot(self.profile))

    def _route(self, observation: dict[str, Any]) -> dict[str, Any]:
        if self.owner_path.exists():
            owner = json.loads(self.owner_path.read_text(encoding="utf-8"))
            return flight_observation.with_mission_route(observation, owner.get("briefing", {}))
        return observation

    def call(self, name: str, arguments: dict[str, Any]) -> Any:  # noqa: PLR0911 - typed dispatch
        if name not in TOOLS:
            raise InvalidInputError("Unknown mission tool.")
        args = TOOLS[name][0].model_validate(arguments)
        if self.stop.is_set() and name != "mission_stop":
            raise InterruptedError("Mission request cancelled.")
        if isinstance(args, contracts.MissionStart):
            return (
                self.start(args.mission)
                if name == "mission_start"
                else mission_catalog.briefing(Path(args.mission))
            )
        if isinstance(args, contracts.MissionPause):
            return self.pause(args.paused)
        if isinstance(args, contracts.CommandSearch):
            return dcs_tools.list_commands(self.profile, args.query, args.offset)
        if isinstance(args, contracts.MissionCommand):
            return dcs_tools.execute(
                self.store.settings(),
                args.command_id,
                args.value,
                args.aircraft,
                args.session,
                self.stop,
            )
        if isinstance(args, contracts.MissionWait):
            if self.stop.wait(args.seconds):
                raise InterruptedError("Wait cancelled.")
            return self.observe()
        if isinstance(args, contracts.FlightStep):
            result = flight_step.execute(self.store.settings(), args, self.stop)
            result["observation"] = self._route(result["observation"])
            return result
        if isinstance(args, contracts.MissionFinish):
            return {**args.model_dump(), "verification": "agent_claim_only"}
        if name == "mission_stop":
            return self.close()
        return self.observe()
