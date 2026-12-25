# SPDX-License-Identifier: GPL-3.0-or-later
"""DCS MCP stdio server: the same catalogue, observations and command workflow as Joker."""

import argparse
import threading
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import JsonValue

from dcsctl.adapters import cockpit_ops, dcs_tools, mission_tools, slash_commands
from dcsctl.adapters.chat_store import ChatStore, default_home
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.semantic_guard import is_destructive_request


def create_server(store: ChatStore) -> FastMCP:
    server = FastMCP(
        "Joker DCS",
        instructions=(
            "Use simulator_status to identify the current aircraft. Discover installed commands "
            "and DCS-BIOS telemetry before using them. Human and AI share these tools. "
            "Execute only actions the user requests. "
            "State observations can be stale or unavailable."
        ),
    )

    def profile() -> Path:
        return Path(store.settings().dcs_dir)

    missions = mission_tools.MissionTools(store)

    @server.tool()
    def mission_start(mission: str) -> dict[str, Any]:
        """Start a .miz through Joker; return loaded cockpit and briefing. No flight script."""
        return missions.start(mission)

    @server.tool()
    def mission_stop() -> dict[str, Any]:
        """Gracefully shut down the DCS process owned by Joker's mission tools."""
        return missions.close()

    @server.tool()
    def mission_pause(paused: bool) -> dict[str, Any]:
        """Pause/resume single-player simulation through the shared tools."""
        return missions.pause(paused)

    @server.tool()
    def flight_observe() -> dict[str, Any]:
        """Fresh ownship attitude, position, engines, navigation and route with units."""
        return dict(missions.call("flight_observe", {}))

    @server.tool()
    def mission_briefing(mission: str) -> dict[str, Any]:
        """Read the player briefing/route as data; excludes hidden enemy positions."""
        return dict(missions.call("mission_briefing", {"mission": mission}))

    @server.tool()
    def observe_after(seconds: float) -> dict[str, Any]:
        """Wait up to 15 real seconds and return flight observations; no automatic actions."""
        return dict(missions.call("observe_after", {"seconds": seconds}))

    @server.tool()
    def flight_step(
        aircraft: str, session: str, seconds: float, axes: list[dict[str, Any]], rationale: str = ""
    ) -> dict[str, Any]:
        """Apply discovered axes simultaneously, advance bounded sim time, then pause/observe."""
        return dict(
            missions.call(
                "flight_step",
                {
                    "aircraft": aircraft,
                    "session": session,
                    "seconds": seconds,
                    "axes": axes,
                    "rationale": rationale,
                },
            )
        )

    @server.tool()
    def simulator_status() -> dict[str, str]:
        """Read current simulator aircraft/session/status without changing it."""
        return dcs_tools.identity(profile())

    @server.tool()
    def search_commands(query: str = "", offset: int = 0, aircraft: str = "") -> dict[str, Any]:
        """Browse installed command IDs, keybinds, argument schemas and availability (live or offline)."""
        if aircraft:
            return dcs_tools.list_commands(profile(), query, offset, aircraft)
        return dcs_tools.list_commands(profile(), query, offset)

    @server.tool()
    def search_bindings(
        query: str = "", aircraft: str = "", only_bound: bool = False, limit: int = 25
    ) -> dict[str, Any]:
        """Search merged DCS controls and physical keyboard/HOTAS keybinds offline or live."""
        return dcs_tools.search_bindings(profile(), query, aircraft, only_bound, limit)

    @server.tool()
    def dump_controls(aircraft: str, output_path: str = "") -> dict[str, Any]:
        """Dump the complete merged control + physical keybind inventory for an aircraft."""
        destination: Path | None = None
        if output_path.strip():
            if not store.settings().commands_enabled:
                raise InvalidInputError(
                    "Writing control dumps requires cockpit commands opt-in; omit output_path for read-only output."
                )
            export_root = (store.path.parent / "exports").resolve()
            candidate = (export_root / Path(output_path.strip()).name).resolve()
            if (
                Path(output_path.strip()).is_absolute()
                or ".." in Path(output_path.strip()).parts
                or not candidate.is_relative_to(export_root)
            ):
                raise InvalidInputError(
                    "output_path must be a relative filename inside the dcsctl exports directory."
                )
            destination = candidate
        return dcs_tools.dump_controls(profile(), aircraft, destination)

    @server.tool()
    def list_workflows(aircraft: str = "") -> dict[str, Any]:
        """List read-only manual-grounded aircraft workflows (cold start, takeoff, landing, radar lock, etc.)."""
        return dcs_tools.list_workflows(profile(), aircraft)

    @server.tool()
    def get_workflow(workflow: str, aircraft: str = "") -> dict[str, Any]:
        """Read one workflow protocol hydrated with installed command IDs, physical keybinds, and telemetry checks."""
        return dcs_tools.get_workflow(profile(), workflow, aircraft)

    @server.tool()
    def search_telemetry(query: str = "", offset: int = 0) -> dict[str, Any]:
        """Discover all installed DCS-BIOS outputs, including read-only telemetry."""
        return dcs_tools.telemetry_fields(profile(), query, offset)

    @server.tool()
    def read_telemetry(identifiers: list[str]) -> dict[str, Any]:
        """Read fresh telemetry; preserve units, freshness and unavailable states."""
        return dcs_tools.observe(profile(), identifiers)

    @server.tool()
    def execute_command(
        command_id: str,
        aircraft: str,
        session: str,
        value: JsonValue = None,
        conversation_id: str = "default",
    ) -> str:
        """Execute an explicitly requested installed command, using its discovery session.

        Requires Joker's cockpit-command opt-in and all existing execution checks.
        Destructive controls stage a 20s confirmation for confirm_pending_action.
        """
        settings = store.settings()
        return _maybe_stage_destructive(
            settings, profile(), command_id, aircraft, session, value, conversation_id
        ) or dcs_tools.execute(settings, command_id, value, aircraft, session, threading.Event())

    _register_ops_tools(server, store, profile)

    @server.tool()
    def command_prompt(text: str, conversation_id: str) -> str:
        """Use Joker's /control -> option -> value workflow; /cancel discards a prompt.

        Use a stable, unique conversation_id for this caller. No language inference.
        """
        return slash_commands.reply(store, "mcp:" + conversation_id, text, threading.Event()) or (
            "Start with /commands or /<control words>."
        )

    return server


def _maybe_stage_destructive(  # noqa: PLR0913, PLR0917 - explicit MCP confirmation boundary
    settings: Any,
    profile_path: Path,
    command_id: str,
    aircraft: str,
    session: str,
    value: JsonValue,
    conversation_id: str,
) -> str | None:
    if not (settings.commands_enabled and settings.dcs_dir.strip()):
        return None
    matches = [
        t
        for t in dcs_tools.commands(profile_path, aircraft)
        if dcs_tools.command_id(t) == command_id
    ]
    if len(matches) != 1 or not is_destructive_request("", matches[0].label, value):
        return None
    state = dcs_tools.identity(profile_path)
    if (state["aircraft"], state["session"]) != (aircraft, session):
        raise InvalidInputError("Aircraft/session changed. Start the command again.")
    return cockpit_ops.stage_destructive(
        "mcp:" + conversation_id, command_id, aircraft, session, matches[0].label, value
    )


def _register_ops_tools(server: FastMCP, store: ChatStore, profile: Any) -> None:
    @server.tool()
    def send_radio_menu(steps: str) -> str:
        """Send a bounded DCS radio comms menu sequence or preset (e.g. 'atc,1,1' or 'open,f10,f2')."""
        return cockpit_ops.send_radio(store.settings(), steps, threading.Event())

    @server.tool()
    def trigger_view(name: str) -> str:
        """Switch desktop DCS camera view or utility (cockpit, external, flyby, chase, map, kneeboard, active_pause; no VR)."""
        return cockpit_ops.send_view(store.settings(), name, threading.Event())

    @server.tool()
    def command_jester(action: str) -> str:
        """Issue a verified Heatblur F-14A/B/BU Jester or Iceman command (e.g. break_lock, tid_100, wcs_tws, iceman_hold)."""
        return cockpit_ops.send_jester(store.settings(), action, threading.Event())

    @server.tool()
    def awacs_call(mode: str = "bogey_dope") -> dict[str, Any]:
        """NATO brevity AWACS/GCI call: picture, bogey_dope, declare, bullseye, or divert."""
        return cockpit_ops.awacs_call(profile(), mode)

    @server.tool()
    def build_scenario(  # noqa: PLR0913, PLR0917 - explicit MCP scenario parameters
        aircraft: str,
        airfield: str = "vaziani",
        start_mode: str = "cold",
        time_of_day: str = "sunset",
        bandit_aircraft: str = "",
        bandit_count: int = 1,
        bandit_distance_nm: float = 35.0,
        bandit_altitude_ft: float = 18000.0,
        include_awacs: bool = True,
        include_tanker: bool = False,
        filename: str = "",
    ) -> dict[str, Any]:
        """Generate a launchable Caucasus .miz scenario for an installed DCS aircraft under Saved Games/DCS/Missions/Joker."""
        dcs_dir = store.settings().dcs_dir.strip()
        if not dcs_dir:
            raise InvalidInputError("Configure the DCS profile in Settings first.")
        return cockpit_ops.build_scenario(
            Path(dcs_dir),
            aircraft,
            airfield=airfield,
            start_mode=start_mode,
            time_of_day=time_of_day,
            bandit_aircraft=bandit_aircraft,
            bandit_count=bandit_count,
            bandit_distance_nm=bandit_distance_nm,
            bandit_altitude_ft=bandit_altitude_ft,
            include_awacs=include_awacs,
            include_tanker=include_tanker,
            filename=filename,
        )

    @server.tool()
    def confirm_pending_action(conversation_id: str = "default") -> str:
        """Confirm and execute a staged destructive cockpit command within its 20s TTL."""
        return cockpit_ops.confirm_destructive(
            store.settings(), "mcp:" + conversation_id, threading.Event()
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Joker DCS MCP server (stdio)")
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--dcs-dir", type=Path)
    args = parser.parse_args()
    store = ChatStore(args.home)
    if args.dcs_dir:
        store.save_settings(store.settings().model_copy(update={"dcs_dir": str(args.dcs_dir)}))
    create_server(store).run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover - subprocess entry point
    main()
