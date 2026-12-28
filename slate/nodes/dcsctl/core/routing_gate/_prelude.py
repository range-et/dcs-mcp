# SPDX-License-Identifier: GPL-3.0-or-later
"""Zero-latency deterministic complexity gate routing turns to slimmed local LLM or cloud."""

RouteTarget = Literal["local", "cloud"]
LocalMode = Literal["none", "command", "power", "checklist", "vector"]

LOCAL_MAX_WORDS = 8
LOCAL_MAX_CANDIDATES = 5

_COMPOUND_RE = re.compile(r"\b(?:and|then|also|plus|after|before)\b|;", re.IGNORECASE)
_OPS_OR_COMPLEX_RE = re.compile(
    r"\b(?:jester|iceman|awacs|bogey|dope|picture|declare|bullseye|divert|nearest|closest|"
    r"radio|atc(?!\s+(?:on|off|engage|disengage|toggle))|tanker|wingman|view|camera|external|flyby|chase|kneeboard|scenario|"
    r"mission|spawn|highlight|where|show|workflow|workflows|keybind|keybinds|binding|bindings|hotkey|hotkeys|procedure|checklist|countermeasure|"
    r"countermeasures|cms|chaff|flare|flares|engineer|assist|telemetry|status|report|"
    r"check|stores|fuel|rounds|missiles|confirm|confirmed|yes|yeah|yep|affirm|affirmative|"
    r"proceed|execute|approved|do\s+it|cancel|abort|stop|negative|disregard|"
    r"help|why|explain|advice|advise|squeeze|better|best)\b",
    re.IGNORECASE,
)
_LOCK_QUERY_RE = re.compile(r"\b(?:lock|bandit|bogey|radar|stt|tws|acm|bvr)\b", re.IGNORECASE)
_AXIS_REQUEST_RE = re.compile(
    r"\b(?:throttle|thrust|afterburner|burner|rpm|prop|propeller|mixture|pitch|roll|rudder|trim|axis)\b|%",
    re.IGNORECASE,
)

LOCAL_SYSTEM_COMMAND = (
    "You map one short cockpit command to ONE installed control ID from the list below "
    "(LG=Landing Gear, DN=Down, UP=Up, SPD BRK=Speedbrake/Boards, TMS=Target Lock, DGFT=Dogfight). "
    "Execute the pilot's requested control directly without second-guessing flight state: "
    "call execute_command with the exact matching command_id and value (null for bind/action/fixed_step, "
    "or an integer in the shown range only when the switch encoding is unambiguous; "
    "prefer directional bind controls over ambiguous set_state switches). "
    "Call escalate ONLY if no listed control matches the requested control or direction."
)
LOCAL_SYSTEM_POWER = (
    "You map one short aircraft power preset phrase to set_power_mode. "
    "Call set_power_mode with the exact normalized mode shown below, or call escalate if uncertain."
)
LOCAL_SYSTEM_CHECKLIST = (
    "You map a pilot cockpit workflow request to coach_procedure. "
    "Call coach_procedure with the exact suggested action, procedure, and coach_mode below, "
    "or call escalate ONLY if the request does not match."
)
LOCAL_SYSTEM_VECTOR = (
    "You map a navigation vector/heading/range request to get_vector. "
    "Call get_vector with the exact suggested target below, or call escalate if uncertain."
)
