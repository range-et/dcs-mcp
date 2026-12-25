# SPDX-License-Identifier: GPL-3.0-or-later
"""Public mission tools shared by terminal, MCP and the model agent. No flight script."""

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
    "get_workflow": (
        contracts.WorkflowLookup,
        "Read manual-grounded workflow steps hydrated with command IDs, keybinds, and telemetry checks.",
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
