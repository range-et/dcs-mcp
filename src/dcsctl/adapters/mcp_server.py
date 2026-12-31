# SPDX-License-Identifier: GPL-3.0-or-later
"""DCS MCP stdio server: the same catalogue, observations and command workflow as Joker."""

import argparse
import threading
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import JsonValue

from dcsctl.adapters import (
    chat_backend,
    cockpit_ops,
    credentials,
    dcs_tools,
    mission_tools,
    sim_registry,
    slash_commands,
    tactical,
    trace_store,
)
from dcsctl.adapters.chat_store import ChatStore, default_home
from dcsctl.assists import checklist_runner, flight_engineer
from dcsctl.core.assists import SimId
from dcsctl.core.env_config import load_dotenv
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.semantic_guard import evaluate_repeat_guard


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
        user_text: str = "",
    ) -> str:
        """Execute an explicitly requested installed command, using its discovery session.

        Requires Joker's cockpit-command opt-in and all existing execution checks.
        In Repeat-Call Guard mode, destructive controls (eject x3; jettison/cutoff x2)
        and weapon release (fox 2/3, pickle, rifle x2) require repeated calls in user_text.
        """
        settings = store.settings()
        return _check_mcp_repeat_guard(
            settings, profile(), command_id, aircraft, session, value, user_text
        ) or dcs_tools.execute(
            settings, command_id, value, aircraft, session, threading.Event(), user_text=user_text
        )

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


def _check_mcp_sim_repeat_guard(
    settings: Any, command_id: str, value: JsonValue, user_text: str
) -> str | None:
    parts = command_id.split(":", 2)
    sim_id = parts[1] if len(parts) == 3 else ""
    if (
        len(parts) != 3
        or not parts[2].strip()
        or sim_id not in settings.enabled_sims
        or sim_id not in ("bms", "nuclear_option")
    ):
        return None
    sim_lit: SimId = "bms" if sim_id == "bms" else "nuclear_option"
    plugin = sim_registry.load_plugin(sim_lit)
    if plugin is None:
        return None
    label, ident = sim_registry._resolve_control_info(plugin, parts[2])
    status, detail = evaluate_repeat_guard(
        user_text, sim_registry._guard_label(label, ident), value
    )
    if status == "mismatch":
        raise InvalidInputError(detail)
    return detail if status == "repeat_required" else None


def _check_mcp_repeat_guard(  # noqa: PLR0913, PLR0917 - explicit MCP repeat-guard boundary
    settings: Any,
    profile_path: Path,
    command_id: str,
    aircraft: str,
    session: str,
    value: JsonValue,
    user_text: str,
) -> str | None:
    if not (settings.commands_enabled and getattr(settings, "confirm_destructive", True)):
        return None
    if command_id.startswith("sim:"):
        return _check_mcp_sim_repeat_guard(settings, command_id, value, user_text)
    if not settings.dcs_dir.strip():
        return None
    matches = [
        t
        for t in dcs_tools.commands(profile_path, aircraft)
        if dcs_tools.command_id(t) == command_id
    ]
    if len(matches) != 1:
        return None
    eff_value = value if matches[0].value_schema else None
    status, detail = evaluate_repeat_guard(user_text, matches[0].label, eff_value)
    if status == "mismatch":
        raise InvalidInputError(detail)
    if status != "repeat_required":
        return None
    state = dcs_tools.identity(profile_path)
    if (state["aircraft"], state["session"]) != (aircraft, session):
        raise InvalidInputError("Aircraft/session changed. Start the command again.")
    return detail


def _register_ops_tools(server: FastMCP, store: ChatStore, profile: Any) -> None:
    @server.tool()
    def send_radio_menu(
        steps: str,
        station: str = "",
        frequency_mhz: float | None = None,
        radio: str = "",
    ) -> str:
        """Send a DCS radio comms menu sequence or preset, auto-tuning COMM1/COMM2 when Realistic Comms requires it (e.g. steps='atc,1,1', station='carrier')."""
        return (
            cockpit_ops.send_radio(
                store.settings(),
                steps,
                threading.Event(),
                station=station,
                frequency_mhz=frequency_mhz,
                radio=radio,
            )
            if (station or radio or frequency_mhz is not None)
            else cockpit_ops.send_radio(store.settings(), steps, threading.Event())
        )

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
        weather: str = "clear",
        situation: str = "",
        use_carrier: bool = False,
        seed: int | None = None,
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
            weather=weather,
            situation=situation,
            use_carrier=use_carrier,
            seed=seed,
        )

    @server.tool()
    def spawn_aircraft(aircraft: str, side: str = "hostile", distance_nm: float = 5.0) -> str:
        """Spawn one passive AI aircraft ahead of the player in single-player DCS."""
        settings = store.settings()
        if not settings.commands_enabled:
            raise InvalidInputError("Enable cockpit commands in Settings first.")
        return tactical.spawn_aircraft(profile(), aircraft, side, distance_nm)

    @server.tool()
    def highlight_switch(query: str) -> str:
        """Highlight/box a clickable 3D cockpit switch or report its physical keybind."""
        settings = store.settings()
        return cockpit_ops.highlight_switch(
            profile(),
            query,
            enabled_sims=settings.enabled_sims,
            allow_send=settings.commands_enabled,
        )

    @server.tool()
    def flight_context() -> dict[str, Any]:
        """Read normalized live flight, stores, RWR/threat, and enabled-sim status."""
        settings = store.settings()
        dcs_summary = cockpit_ops.live_flight_context(profile()) if settings.dcs_dir.strip() else ""
        opt = sim_registry.active_optional_sim(settings.enabled_sims)
        return {
            "dcs_summary": dcs_summary,
            "optional_sim": None
            if opt is None
            else {
                "sim": opt[0].sim_id,
                "flight": opt[1].model_dump(mode="json"),
                "threat": opt[2].model_dump(mode="json"),
            },
            "enabled_sims": list(settings.enabled_sims),
            "auto_countermeasures": settings.auto_countermeasures,
            "auto_engine_management": settings.auto_engine_management,
            "confirm_destructive": settings.confirm_destructive,
        }

    @server.tool()
    def set_auto_cms(enabled: bool) -> str:
        """Enable or disable Joker automatic countermeasures (Auto-CMS) co-pilot assist."""
        store.save_settings(store.settings().model_copy(update={"auto_countermeasures": enabled}))
        return "Auto countermeasures enabled." if enabled else "Auto countermeasures disabled."

    @server.tool()
    def set_engine_assist(enabled: bool) -> str:
        """Enable or disable Joker modular Flight Engineer assist (DCS/BMS)."""
        store.save_settings(store.settings().model_copy(update={"auto_engine_management": enabled}))
        return "Flight Engineer assist enabled." if enabled else "Flight Engineer assist disabled."

    @server.tool()
    def set_power_mode(mode: str) -> str:
        """Apply an aircraft-agnostic one-phrase power preset (combat, climb, cruise, max continuous, radiators auto, idle)."""
        return flight_engineer.execute_power_mode(store.settings(), mode, threading.Event())

    @server.tool()
    def recent_traces(limit: int = 20) -> list[dict[str, Any]]:
        """Read recent Joker request-linked traces (utterance, route, reply, outcome)."""
        return trace_store.recent_traces(store, max(1, min(limit, 100)))

    @server.tool()
    def get_vector(target: str = "bandit") -> dict[str, Any]:
        """Instant heading, turn, range NM, clock, altitude delta, and ETA to waypoint, bullseye, bandit, or base."""
        return dcs_tools.get_vector(profile(), target, enabled_sims=store.settings().enabled_sims)

    @server.tool()
    def browse_command_tree(
        branch: str = "", phase: str = "", aircraft: str = "", limit: int = 24
    ) -> dict[str, Any]:
        """Browse overlapping cockpit command branches for the active aircraft/sim."""
        return dcs_tools.browse_command_tree(
            profile(),
            branch,
            phase,
            aircraft,
            limit,
            enabled_sims=store.settings().enabled_sims,
        )

    @server.tool()
    def coach_procedure(
        action: str = "start",
        procedure: str = "",
        coach_mode: str = "coach",
        aircraft: str = "",
    ) -> str:
        """Run or control unified executable cockpit checklists in 'coach' or 'auto' mode."""
        return checklist_runner.handle_checklist_tool(
            store.settings(),
            {
                "action": action,
                "procedure": procedure,
                "coach_mode": coach_mode,
                "aircraft": aircraft,
            },
            threading.Event(),
        )

    @server.tool()
    def spend_report() -> dict[str, Any]:
        """Return 4-tier (zero-LLM, local LFM, cloud mini, frontier) token spend and top cloud-leaking intents."""
        return trace_store.usage_summary(store)

    @server.tool()
    def ask_joker(text: str, conversation_id: str = "default") -> str:
        """Route a live natural-language or slash request through Joker's OpenRouter loop."""
        if store.settings().router == "relay":
            raise InvalidInputError("ask_joker requires catalogue/OpenRouter mode (not relay).")
        chat_id = "mcp:" + conversation_id
        key = credentials.load(store.path.parent)
        return chat_backend.respond(store, chat_id, text, threading.Event(), key)


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Joker DCS MCP server (stdio)")
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--profile", choices=("prod", "dev"), default="")
    parser.add_argument("--dcs-dir", type=Path)
    args = parser.parse_args()
    home = args.home if args.home is not None else default_home(args.profile)
    store = ChatStore(home)
    if args.dcs_dir:
        store.save_settings(store.settings().model_copy(update={"dcs_dir": str(args.dcs_dir)}))
    create_server(store).run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover - subprocess entry point
    main()
