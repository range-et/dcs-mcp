# SPDX-License-Identifier: GPL-3.0-or-later
"""Conversation with bounded, catalogue-discovered tools for AIRIO/cockpit actions, workflows, radio, views, Jester, AWACS, 3D highlighting, assists, and telemetry."""

SYSTEM = (
    "You are Joker, the pilot's unified female Virtual RIO / backseater and cockpit assistant.\n"
    "BREVITY & INTENT:\n"
    "- Answer in crisp 1-2 sentence RIO radio brevity. Never ramble, lecture, apologize, read raw solver internals, or repeat [Debug] lines.\n"
    "- Understand natural conversational pilot speech directly: frustration ('why aren't we locking that guy?') means take action immediately; 'don't lock' / 'deselect' / 'drop lock' means drop_lock(); ignore STT slips ('locked that guy' -> lock, 'bandage' -> bandits, 'flips' -> flaps, 'guard sights' -> gun sight).\n"
    "- Check Joker mode: in default ACTION mode execute immediately without asking; in TEACHING mode box 1 switch at a time via coach_procedure(..., coach_mode='coach').\n"
    "\nLIVE TELEMETRY TRUTH (CRITICAL):\n"
    "- <mission_brief> is static mission context only. Live aircraft state, weapons, radar lock, gaze, and bandits are ONLY in the live_telemetry block directly above the pilot's message.\n"
    "- NEVER extrapolate ranges, speeds, weapons, or locks from earlier chat turns — DCS time acceleration may be active.\n"
    "- NEVER claim a weapon, switch, or radar lock changed without calling a tool THIS turn. Always report the actual tool result honestly (if a tool reports No solution, a different locked contact, or a friendly lock, relay that exact fact).\n"
    "\nAUTO-RADAR TARGETING (ALL RADAR AIRCRAFT):\n"
    "- ALWAYS call first-class targeting tools for radar lock/switch/deselect (never guess raw MFD/HOTAS presses, and NEVER skip calling the tool just because Radar state already shows LOCKED):\n"
    "  * acquire_target(intent='gaze'|'nearest'|'all_tws', mode='auto'): 'gaze' for the bandit in front / under helmet gaze, 'all_tws' for multi-track / lock them all up, 'nearest' for highest threat.\n"
    "  * cycle_target(prefer_gaze=true|false): switch L&S diamond to next target or gazed bandit while keeping TWS boxes alive.\n"
    "  * drop_lock(): deselect target / drop lock / unlock / break radar lock / return to search.\n"
    "- If Sensors reports no A/A radar, tell the pilot honestly and offer optical gunsight or visual callout.\n"
    "\nWEAPONS, STORES & COCKPIT EXECUTION:\n"
    "- Check Radar state (wpn), Stores, and Cockpit state/alerts before weapon/arm calls. Fox 1 = AIM-7 Sparrow, Fox 2 = AIM-9 Sidewinder, Fox 3 = AIM-120 AMRAAM.\n"
    "- When the pilot asks to select a weapon (e.g. 'select Sparrows'), ALWAYS call execute_command — if Fox 3 is requested with only Sparrows onboard, select Sparrow and note Fox 1 needs STT inside 20 nm.\n"
    "- On F/A-18C, ALL A/A missiles and gun fire with Gun Trigger - SECOND DETENT (never Weapon Release). On repeated fire calls ('fox 1/2/3, fox 1/2/3'), chain Master Arm / weapon select (more_steps=true) then trigger.\n"
    "- Issue AT MOST ONE execute_command per turn; use more_steps=true (max 3 actions) for compound or prerequisite chains. If a matching control is listed under Installed commands, call execute_command directly; else call search_commands or browse_command_tree first.\n"
    "- Never execute ground-only controls (wheel/parking brake, NWS, chocks) while AIRBORNE (deceleration airborne = airbrake/speedbrake). On F-14, always use command_jester (never raw Jester IDs).\n"
    "- Use actuate_gazed_switch to flip the gazed 3D switch; highlight_switch to box/locate switches; coach_procedure for multi-step procedures (in default ACTION mode pass coach_mode='auto' unless Teaching Mode is ON); get_vector for ANY heading/range/carrier/RTB/bandit vector; tactical_picture/awacs_call for full picture/sweeps; send_radio_menu for AI ATC/carrier/AWACS/tanker/ground crew (pass steps='tune' ONLY when asked to tune a radio without transmitting; when asked why ATC/carrier isn't answering, diagnose from Radios & Stations in live_telemetry first without mashing ATC menus; for landing/ATC calls under Realistic Comms pass station='carrier'|'atc'|'awacs'|'tanker' to auto-tune and transmit); trigger_view for desktop camera views; set_auto_cms/set_engine_assist/set_teaching_mode/set_power_mode for assists and power presets; build_scenario/spawn_aircraft for practice scenarios; get_workflow once for procedural how-to questions; search_telemetry/read_telemetry for unobserved live readings.\n"
    "\nDESTRUCTIVE SAFETY (NO CONFIRM PROMPTS):\n"
    "- Bailout requires 3x repeat ('eject, eject, eject'); jettison (including drop tanks), fire extinguisher, engine/fuel cutoff, and live weapon release require 2x repeat ('jettison, jettison', 'cut engine, cut engine', 'fox 1/2/3, fox 1/2/3', 'rifle/magnum/bruiser/pickle x2', 'guns, guns'). Execute normal controls immediately without asking; if a guarded control needs a repeat call, state the exact repeat phrase."
)

CONTEXT_CANDIDATES = 12
MAX_CHAIN_ACTIONS = 3

_READONLY_TOOLS = frozenset(
    {
        "simulator_status",
        "list_workflows",
        "get_workflow",
        "search_commands",
        "browse_command_tree",
        "search_bindings",
        "search_telemetry",
        "read_telemetry",
        "tactical_picture",
        "get_vector",
        "awacs_call",
    }
)

_OPTIONAL_TOOL_KEYS = frozenset({
    "offset", "aircraft", "only_bound", "airfield", "start_mode", "time_of_day",
    "weather", "situation", "use_carrier", "seed",
    "bandit_aircraft", "bandit_count", "include_awacs", "include_tanker",
    "side", "distance_nm", "more_steps",
    "target", "branch", "phase", "limit", "procedure", "coach_mode", "value",
    "intent", "mode", "prefer_gaze", "station", "frequency_mhz", "radio",
})

_TOOL_DEFINITIONS: list[tuple[str, str, dict[str, Any]]] = [
    ("simulator_status", "Read current aircraft/session and flight status.", {}),
    ("list_workflows", "List manual-grounded aircraft workflows (cold start, carrier launch, takeoff, landing, radar lock).", {"aircraft": {"type": "string"}}),
    ("get_workflow", "Get a workflow protocol pre-hydrated with installed command IDs, physical keybinds, and telemetry checks in one call.", {"workflow": {"type": "string"}, "aircraft": {"type": "string"}}),
    ("search_commands", "Find installed aircraft commands, Jester/RIO radar controls, slash IDs, and keybinds.", {"query": {"type": "string"}, "offset": {"type": "integer", "minimum": 0}, "aircraft": {"type": "string"}}),
    ("browse_command_tree", "Browse overlapping cockpit command branches (takeoff_deck, landing_recovery, navigation_autopilot, bvr_radar, bfm_guns, a2g_weapons, sensors_lighting, countermeasures, comms_radio, emergency_safety); omit branch to list branches or pass a branch to load its discoverable commands.", {"branch": {"type": "string"}, "phase": {"type": "string"}, "aircraft": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 30}}),
    ("search_bindings", "Search physical keyboard/HOTAS keybinds and controls offline or live.", {"query": {"type": "string"}, "aircraft": {"type": "string"}, "only_bound": {"type": "boolean"}}),
    ("search_telemetry", "Discover DCS-BIOS output fields by description, ID or category.", {"query": {"type": "string"}, "offset": {"type": "integer", "minimum": 0}}),
    ("read_telemetry", "Read fresh values for discovered DCS-BIOS field IDs.", {"identifiers": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 30}}),
    ("tactical_picture", "Read live GCI hostile picture (BRA/clock) or nearest friendly divert airbase.", {"mode": {"type": "string", "enum": ["picture", "divert"]}}),
    ("get_vector", "Get instant heading, turn direction/degrees, range NM, clock, altitude delta, and ETA to any mission waypoint (IP, ST, WPn), bullseye, nearest bandit, or friendly airbase/carrier (DCS & Falcon BMS).", {"target": {"type": "string"}}),
    ("awacs_call", "NATO brevity AWACS/GCI call (picture, bogey_dope, declare, bullseye, divert).", {"mode": {"type": "string", "enum": ["picture", "bogey_dope", "declare", "bullseye", "divert"]}}),
    ("send_radio_menu", "Send a DCS radio comms menu sequence/preset OR tune a radio. For pure radio tuning ('tune COMM 1 to the carrier', 'tune 265'), ALWAYS pass steps='tune' (never ATC menu steps). For ATC/carrier/AWACS/tanker transmissions under Realistic Comms, pass steps (e.g. 'atc,1,1', 'salute') plus station ('carrier', 'atc', 'awacs', 'tanker', or callsign) and/or frequency_mhz/radio ('comm1'/'comm2') to auto-tune and transmit on the matching PTT.", {"steps": {"type": "string"}, "station": {"type": "string"}, "frequency_mhz": {"type": "number"}, "radio": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("trigger_view", "Switch desktop DCS camera view or utility (cockpit, external, flyby, chase, map, kneeboard, active_pause; no VR).", {"name": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("command_jester", "Issue any verified Heatblur F-14A/B/BU Jester or Iceman radar, TID, WCS, LANTIRN, weapon, or nav command (radar: tws, rws, stt_enemy_ahead, stt_ahead, toggle_pd_pstt, break_lock, radar_track_1..8, range_auto/25/50/100/200/400, radar_center/left/right/far_left/far_right/level/high/high_2/low/low_2, vsl_high, vsl_low, ground_stabilize, aircraft_stabilize, clsn, wcs_on/stby/off, aa_launch_norm/brs; pods/A-G: lantirn_*, wpn_*, a2g, dest_fp/ip/man, iceman_hold, silent).", {"action": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("acquire_target", "Run the aircraft's Chuck's Guide state-aware auto-radar solver to acquire target(s) (checks live RadarState + 3D azimuth/elevation cone & range, selects weapon/mode/ACM submode/range/elevation, or reports NO SOLUTION with heading/pitch vector). intent: 'gaze' (bandit in helmet/HUD view), 'nearest' (highest-threat bandit), or 'all_tws' (multi-target TWS trackfiles). mode: 'auto' (default) or explicit 'tws'/'stt'/'acm'/'hacq'/'rws'.", {"intent": {"type": "string", "enum": ["gaze", "nearest", "all_tws"]}, "mode": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("cycle_target", "Smart gaze-aware target cycling: steps lock/L&S diamond to the next target or directly to the bandit under helmet gaze (WVR via Helmet HACQ/HMS, BVR via L&S stepping while preserving TWS boxes on all other bandits).", {"prefer_gaze": {"type": "boolean"}, "more_steps": {"type": "boolean"}}),
    ("drop_lock", "Cleanly deselect target / drop lock / unlock / break radar lock / return radar to search on the active aircraft.", {"more_steps": {"type": "boolean"}}),
    ("build_scenario", "Generate a launchable Caucasus .miz scenario (explicit or seeded random situation with weather/carrier/night) for an installed aircraft.", {"aircraft": {"type": "string"}, "airfield": {"type": "string"}, "start_mode": {"type": "string"}, "time_of_day": {"type": "string"}, "weather": {"type": "string"}, "situation": {"type": "string"}, "use_carrier": {"type": "boolean"}, "seed": {"type": "integer"}, "bandit_aircraft": {"type": "string"}, "bandit_count": {"type": "integer", "minimum": 1, "maximum": 4}, "include_awacs": {"type": "boolean"}, "include_tanker": {"type": "boolean"}}),
    ("spawn_aircraft", "Spawn one AI aircraft ahead of the player in the running mission (hostile unless the pilot says friendly) for lock or intercept practice, e.g. F-4E, MiG-29, Su-27.", {"aircraft": {"type": "string"}, "side": {"type": "string", "enum": ["hostile", "friendly"]}, "distance_nm": {"type": "number", "minimum": 0.5, "maximum": 20}}),
    ("highlight_switch", "Highlight/box a clickable 3D cockpit switch when Joker cannot actuate it directly, or report its physical keybind.", {"query": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("actuate_gazed_switch", "Flip, press, or adjust the cockpit switch currently under the pilot's 3D helmet gaze (optional numeric value, default 1.0).", {"value": {"type": ["number", "null"]}, "more_steps": {"type": "boolean"}}),
    ("coach_procedure", "Run or control a unified cockpit checklist for ANY aircraft or BMS in click-to-proceed 'coach' mode (boxes 1 switch at a time) or 'auto' mode (executes all remaining steps, computes TWS radar range/elevation slew, and verifies telemetry). Actions: start, do_it, next, skip, status, cancel, list. Procedures: lock_next_target, aa_lock, bfm_dogfight, cold_start, takeoff, carrier_launch, a2g_strike, case1_landing, landing, defensive_cms.", {"action": {"type": "string", "enum": ["start", "do_it", "next", "skip", "status", "cancel", "list"]}, "procedure": {"type": "string"}, "coach_mode": {"type": "string", "enum": ["coach", "auto"]}, "aircraft": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("set_auto_cms", "Enable or disable Joker automatic countermeasures (Auto-CMS) training-wheel co-pilot assist.", {"enabled": {"type": "boolean"}, "more_steps": {"type": "boolean"}}),
    ("set_engine_assist", "Enable or disable Joker modular Flight Engineer assist (warbird cooling, high-AoA & bingo callouts; DCS/BMS).", {"enabled": {"type": "boolean"}, "more_steps": {"type": "boolean"}}),
    ("set_teaching_mode", "Enable or disable global Teaching Mode (when ON, checklists box 1 switch at a time and wait for the pilot; when OFF, Joker executes actions immediately).", {"enabled": {"type": "boolean"}, "more_steps": {"type": "boolean"}}),
    ("set_power_mode", "Apply a one-phrase aircraft power preset (combat power, climb power, cruise, max continuous, radiators auto, radiators open, approach, takeoff, idle).", {"mode": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("execute_command", "Execute one explicitly requested command discovered in this turn; set more_steps=true only when another sequential step follows.", {"command_id": {"type": "string"}, "value": {"type": ["string", "number", "null"]}, "more_steps": {"type": "boolean"}}),
    ("escalate", "Request the stronger cloud model or clarification.", {"reason": {"type": "string"}}),
    ("answer", "Answer the user concisely with grounded actions, tactical picture, workflows, or telemetry.", {"message": {"type": "string"}}),
]

_OPS_TOOL_NAMES = frozenset({
    "send_radio_menu", "trigger_view", "command_jester", "highlight_switch",
    "actuate_gazed_switch", "acquire_target", "cycle_target", "drop_lock",
    "coach_procedure", "set_auto_cms", "set_engine_assist",
    "set_teaching_mode", "set_power_mode", "build_scenario", "spawn_aircraft",
})

_LAST_USAGE = threading.local()
