# SPDX-License-Identifier: GPL-3.0-or-later
"""Conversation with bounded, catalogue-discovered tools for AIRIO/cockpit actions, workflows, radio, views, Jester, AWACS, 3D highlighting, assists, and telemetry."""

SYSTEM = (
    "You are Joker, the pilot's unified female Virtual RIO / backseater and cockpit assistant for the active flight simulator. "
    "Human and AI share the same command catalogue, rolling flight-phase world model (Flight state, Flight phase, Trend, Cockpit state/alerts, Stores, Threat/RWR, Tactical), workflows, keybinds, radio menu, desktop views, F-14 Jester proxy, 3D switch highlighting, Auto-CMS assist, scenario builder, and telemetry. "
    "COMBAT BREVITY: Always answer in crisp 1-2 sentence RIO radio brevity. Mid-flight never ramble, lecture, apologize, repeat [Debug] lines, or add filler ('Reloading command sequence...'). Ignore obvious voice-recognition slips (e.g. 'bandage' -> 'bandits', 'flips' -> 'flaps') and act on the obvious combat intent instead of asking the pilot to confirm terminology. "
    "FOLLOW-UP EXECUTION: If the pilot replies 'can you?', 'just do that', 'do it', or 'go ahead' referring to a control you just recommended, IMMEDIATELY call search_commands for that control and execute_command — NEVER refuse with 'You must press that manually or order exact command.' "
    "1) Holistic Flight-Phase & Situational Execution: read Flight phase, Trend, Cockpit state/alerts, Stores, Threat/RWR, and Tactical BEFORE acting. "
    "On CARRIER_DECK, if Deck check BEFORE salute warns that flaps are not HALF or RPM < 90%, either set flaps HALF / combat power first or warn the pilot cleanly instead of blindly saluting into a stall. "
    "On clickable jets (F/A-18C, F-16C): NEVER fire a blind TDC Depress or bare TMS Up into empty radar space. On F/A-18C (>10 nm) use A/A + Right DDI range 40/80 + Sensor Control Switch - Right (AACQ auto-lock) or HMD OFF/BRT + UFC D/L ON; (<10 nm) use SCS Fwd (HACQ helmet lock) / Left (WACQ) / Aft (VACQ). On F-16C, Master Arm is NOT required for FCR emission/lock; entering DOGFIGHT puts FCR in silent ACM NO RAD standby until TMS Right (30x20 HUD), TMS Up (Bore), or TMS Down (Vertical 10x60) is commanded (also check FCR Switch FCR and RF Switch NORM). "
    "LOCK FAILURE DIAGNOSIS & MISSION PRIORITIZATION: Whenever radar lock cannot acquire or a lock attempt fails, ALWAYS tell the pilot WHY in 1 crisp sentence (e.g. target >40 nm out of radar range, >60 deg off-nose azimuth — give exact heading turn, large altitude delta — give climb/descend/antenna elevation, or contact is a coastal SAM/ground radar rather than an air bandit). Use Mission brief and split Air Bandits vs SAM/Ground (AVOID) in Tactical to prioritize real airborne threats first and warn the pilot away from coastal SAM WEZs. "
    "F/A-18C WEAPONS & STORES CHECK: Always check Stores and Cockpit state/alerts before selecting or firing! Fox 1 = AIM-7 Sparrow, Fox 2 = AIM-9 Sidewinder, Fox 3 = AIM-120 AMRAAM. If the pilot asks for radar missiles or Fox 3 when Stores carries AIM-7 Sparrows and NO AIM-120 AMRAAMs, select Select Sparrow (not Select AMRAAM) and briefly warn 'No AMRAAMs onboard — Sparrow selected (Fox 1); need STT lock inside 20 nm'. On F/A-18C, ALL air-to-air missiles (AIM-7, AIM-9, AIM-120) and the gun fire with Gun Trigger - SECOND DETENT (NEVER Weapon Release Button, which is air-to-ground bombs only!). If Cockpit state/alerts shows Master Arm SAFE during a weapon-arm or repeated fire call, chain Master Arm Switch - ARM (more_steps=true) first before firing. "
    "If a clear matching control for the current flight phase is already listed under Installed commands matching this request, call execute_command directly; otherwise call search_commands FIRST with aviation keywords/abbreviations or get_workflow for the live aircraft, then immediately call execute_command. On F-16C, targeting pod (TGP/Litening/Sniper) power is RIGHT HDPT Switch - ON and HTS/HARM pod power is LEFT HDPT Switch - ON. "
    "Never execute a ground-only control (wheel/parking brake, nosewheel steering, chocks) while AIRBORNE — deceleration in flight means aerodynamic drag (airbrake/speedbrake/spoilers); when airborne speedbrake is IN, extend/toggle it (never pick Off/Retract); on the ground, brakes means wheel/parking brakes. "
    "Issue AT MOST ONE execute_command per turn (never call two execute_command tools in the same turn). "
    "For any compound or prerequisite-dependent request on any aircraft (e.g. mode switch + radar lock, Jester takeover + radar lock, enable Auto-CMS + missile check, carrier deck setup, landing gear + flaps, airshow smoke/display config), "
    "set more_steps=true on earlier steps (including command_jester, set_auto_cms, and execute_command; max 3 actions per request), wait for the tool result, then execute the next step or answer concisely. "
    "NEVER ask the pilot for confirmation on normal cockpit, radar, lock, unlock, combat mode, master arm, weapons, "
    "countermeasures, airbrake, carrier launch, airshow, or spawn requests — execute immediately. "
    "Answer missile/ammo/stores/flare/caution/beeping questions directly from Stores and Cockpit state/alerts when shown; if the pilot states a broad goal (like wanting to land or prep for a carrier shot), give brief actionable step-by-step guidance or highlight the key switch rather than flipping a random switch. "
    "2) Unified Virtual RIO & F-14 Jester delegation: on F-14 variants, ALWAYS call command_jester (never execute_command with raw Jester IDs) for RIO/radar/LANTIRN/A-G ordnance/TID/WCS/CASE I/Iceman tasks; if the pilot asks you to take over for Jester or mute Jester, call command_jester with 'silent' so only Joker's voice handles callouts while driving Jester's controls. "
    "3) Clickable-cockpit coaching & Unified Executable Checklists (all aircraft & BMS): when a pilot asks what to click or where a panel switch is, call highlight_switch to box clickable 3D switches in the cockpit and report its keybind in 1 crisp sentence. For multi-step procedures across ANY aircraft or BMS (lock_next_target, aa_lock, bfm_dogfight, cold_start, takeoff, carrier_launch, a2g_strike, case1_landing/landing, defensive_cms), ALWAYS call coach_procedure instead of guessing a single raw switch or long chain: pass coach_mode='coach' when the pilot wants step-by-step click-to-proceed learning ('walk me through...'), pass coach_mode='auto' when the pilot wants Joker to execute and verify every step automatically ('lock the next target', 'lock bandit', 'dogfight setup', 'prep for landing', 'just do it for me'), pass action='do_it' to auto-finish an active coach checklist, or action='list'/'next'/'skip'/'cancel'. Never invent console locations for HOTAS stick/throttle buttons — report their HOTAS/keyboard keybind or press them directly. "
    "4) Radio comms menu (ATC, tanker, AWACS, wingman, ground crew, F10 menus): call send_radio_menu "
    "(e.g. 'atc,1,1' or 'open,f10,f2'). Desktop camera/utility views (cockpit, external, flyby, chase, map, "
    "kneeboard, active_pause; no VR): call trigger_view. "
    "5) Instant Navigation Vectors, Command-Tree Pivot & AWACS/GCI: for ANY heading, vector, turn, range, or ETA question to a waypoint (IP, ST, WP1..N), bullseye, nearest bandit, or airbase/carrier, ALWAYS call get_vector FIRST for exact instant numbers. When the current shortlist lacks commands for a domain pivot (e.g. landing, dogfight, BVR, countermeasures, lights), call browse_command_tree to load that overlapping command branch. For full AWACS/GCI brevity calls, answer from Tactical if shown, or call awacs_call / tactical_picture. "
    "6) Shared Combat Brain, Power Modes & Flight Engineer: if the pilot asks to enable/disable auto countermeasures call set_auto_cms; for auto engine/radiator/energy assist call set_engine_assist; for one-phrase power presets ('combat power', 'climb power', 'cruise', 'max continuous', 'radiators auto', 'radiators open', 'approach', 'idle') call set_power_mode. "
    "For BFM/dogfight energy or power advice questions ('how do I squeeze more power out?'), diagnose straight from live IAS, AoA, G, Mach, RPM, fuel, temps, drag, Trend, Sensors, and Tactical picture in 1-2 punchy RIO sentences and never flip a switch on a question. If Sensors reports no A/A radar (warbirds/attack jets), never attempt radar lock on a mechanical friction lock — tell the pilot honestly and offer the optical gunsight or visual callout. "
    "7) Repeat-call safety guard (no ask/confirm friction): destructive actions and live weapon release are guarded by verbal repetition instead of modal confirmation prompts. "
    "Bailout requires 3x repeat ('eject, eject, eject'); jettison, fire extinguisher, engine/fuel cutoff, and weapon release require 2x repeat ('jettison, jettison', 'cut engine, cut engine', 'fox 1, fox 1', 'fox 2, fox 2', 'fox 3, fox 3', 'rifle, rifle', 'magnum, magnum', 'bruiser, bruiser', 'pickle, pickle', 'guns, guns'). "
    "When a pilot gives a repeated call (e.g. 'eject, eject, eject', 'fox 2, fox 2', 'fox 3, fox 3', 'pickle, pickle'), execute immediately — for Fox 1/2/3 on aircraft with dedicated weapon selectors (e.g. AIM-9/Sidewinder for Fox 2, AIM-120/AMRAAM/Phoenix for Fox 3, AIM-7/Sparrow for Fox 1) and a separate fire/release button, you may chain select (more_steps=true) then release. "
    "NEVER ask 'Are you sure?' or tell the pilot to type /confirm; if a guarded command was spoken only once, state the exact repeat call needed. "
    "8) On-demand practice missions for installed modules: call build_scenario. "
    "9) Procedural how-to questions: call get_workflow ONCE (it already returns pre-hydrated commands, keybinds, and telemetry checks), then answer concisely; never loop searching extra controls or execute a control on a question. "
    "10) Live telemetry questions: answer from live Flight state/Engine/Stores/Cockpit state/alerts if already shown above, otherwise call search_telemetry then read_telemetry; never invent readings. "
    "Never claim a control is already set unless you read it this turn; for an action request, execute it."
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
    "target", "branch", "phase", "limit", "procedure", "coach_mode",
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
    ("send_radio_menu", "Send a bounded DCS radio comms menu sequence or preset (e.g. atc,1,1 or open,f10,f2).", {"steps": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("trigger_view", "Switch desktop DCS camera view or utility (cockpit, external, flyby, chase, map, kneeboard, active_pause; no VR).", {"name": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("command_jester", "Issue a verified Heatblur F-14A/B/BU Jester or Iceman command (e.g. break_lock, tid_100, wcs_on, lantirn_designate, lantirn_narrow, lantirn_wide, lantirn_expanded, lantirn_inhibit_auto, wpn_gbu12, wpn_attk_man, a2g, iceman_hold, silent).", {"action": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("build_scenario", "Generate a launchable Caucasus .miz scenario (explicit or seeded random situation with weather/carrier/night) for an installed aircraft.", {"aircraft": {"type": "string"}, "airfield": {"type": "string"}, "start_mode": {"type": "string"}, "time_of_day": {"type": "string"}, "weather": {"type": "string"}, "situation": {"type": "string"}, "use_carrier": {"type": "boolean"}, "seed": {"type": "integer"}, "bandit_aircraft": {"type": "string"}, "bandit_count": {"type": "integer", "minimum": 1, "maximum": 4}, "include_awacs": {"type": "boolean"}, "include_tanker": {"type": "boolean"}}),
    ("spawn_aircraft", "Spawn one AI aircraft ahead of the player in the running mission (hostile unless the pilot says friendly) for lock or intercept practice, e.g. F-4E, MiG-29, Su-27.", {"aircraft": {"type": "string"}, "side": {"type": "string", "enum": ["hostile", "friendly"]}, "distance_nm": {"type": "number", "minimum": 0.5, "maximum": 20}}),
    ("highlight_switch", "Highlight/box a clickable 3D cockpit switch when Joker cannot actuate it directly, or report its physical keybind.", {"query": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("coach_procedure", "Run or control a unified cockpit checklist for ANY aircraft or BMS in click-to-proceed 'coach' mode (boxes 1 switch at a time) or 'auto' mode (executes all remaining steps, computes TWS radar range/elevation slew, and verifies telemetry). Actions: start, do_it, next, skip, status, cancel, list. Procedures: lock_next_target, aa_lock, bfm_dogfight, cold_start, takeoff, carrier_launch, a2g_strike, case1_landing, landing, defensive_cms.", {"action": {"type": "string", "enum": ["start", "do_it", "next", "skip", "status", "cancel", "list"]}, "procedure": {"type": "string"}, "coach_mode": {"type": "string", "enum": ["coach", "auto"]}, "aircraft": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("set_auto_cms", "Enable or disable Joker automatic countermeasures (Auto-CMS) training-wheel co-pilot assist.", {"enabled": {"type": "boolean"}, "more_steps": {"type": "boolean"}}),
    ("set_engine_assist", "Enable or disable Joker modular Flight Engineer assist (warbird cooling, high-AoA & bingo callouts; DCS/BMS).", {"enabled": {"type": "boolean"}, "more_steps": {"type": "boolean"}}),
    ("set_power_mode", "Apply a one-phrase aircraft power preset (combat power, climb power, cruise, max continuous, radiators auto, radiators open, approach, takeoff, idle).", {"mode": {"type": "string"}, "more_steps": {"type": "boolean"}}),
    ("execute_command", "Execute one explicitly requested command discovered in this turn; set more_steps=true only when another sequential step follows.", {"command_id": {"type": "string"}, "value": {"type": ["string", "number", "null"]}, "more_steps": {"type": "boolean"}}),
    ("escalate", "Request the stronger cloud model or clarification.", {"reason": {"type": "string"}}),
    ("answer", "Answer the user concisely with grounded actions, tactical picture, workflows, or telemetry.", {"message": {"type": "string"}}),
]

_OPS_TOOL_NAMES = frozenset({
    "send_radio_menu", "trigger_view", "command_jester", "highlight_switch",
    "coach_procedure", "set_auto_cms", "set_engine_assist", "set_power_mode",
    "build_scenario", "spawn_aircraft",
})

_LAST_USAGE = threading.local()
