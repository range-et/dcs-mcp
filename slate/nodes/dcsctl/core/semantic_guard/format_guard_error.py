def format_guard_error(reason: str) -> str:
    raw = reason.strip()
    messages = {
        'question_or_negated': 'Blocked by command guard: the request looked like a question or negation, NOT an aircraft fault. Do not invent radar/power/master-arm issues; answer briefly or ask for a direct command.',
        'opposite_direction': 'Blocked by command guard: selected control moves the opposite direction from what was asked; pick the matching direction control.',
        'flap_mode_mismatch': 'Blocked by command guard: flap position does not match requested flap mode; pick the requested flap control.',
        'mechanical_lock_mismatch': 'Blocked by command guard: control is a mechanical/non-radar lock, not combat target lock.',
        'non_radar_aircraft_lock_blocked': 'Blocked by command guard: this aircraft has no air-to-air radar; tell the pilot briefly instead of locking.',
        'camera_view_mismatch': 'Blocked by command guard: control is a camera view, not a cockpit switch.',
        'electrical_power_mismatch': 'Blocked by command guard: refused unrequested main electrical power switch.',
        'weapon_release_blocked': 'Blocked by command guard: weapon release requires matching repeated call.',
        'destructive_command_blocked': 'Blocked by command guard: destructive command requires matching repeated call.',
        'break_lock_opposite_control': 'Blocked by command guard: control acquires instead of breaking lock.',
        'lock_weapon_fire_mismatch': 'Blocked by command guard: control fires a weapon instead of locking target.'
    }
    return messages.get(raw, raw)
