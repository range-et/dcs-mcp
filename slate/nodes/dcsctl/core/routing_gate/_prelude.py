# SPDX-License-Identifier: GPL-3.0-or-later
"""Zero-regex routing gate: directs speech turns straight to the configured LLM with full tools."""

RouteTarget = Literal["local", "cloud"]
LocalMode = Literal["none", "command", "power", "checklist", "vector"]

LOCAL_MAX_WORDS = 8
LOCAL_MAX_CANDIDATES = 5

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
