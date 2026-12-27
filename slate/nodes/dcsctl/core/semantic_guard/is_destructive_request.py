def is_destructive_request(
    user_text: str, control_label: str = "", control_value: Any = None
) -> str:
    u = user_text.lower()
    lbl = control_label.lower()
    combined = f"{u} {lbl}"
    hard_stops = (
        "eject",
        "jettison",
        "fire ext",
        "cutoff release",
        "cut-off release",
        "throttle - off",
        "throttle off",
        "idle cutoff",
        "idle cut-off",
    )
    if any(tok in combined for tok in hard_stops):
        return "destructive_command_blocked"
    is_zero = control_value in (0, 0.0, "0", False)
    is_valve_open = (
        "fuel" in lbl
        and "valve" in lbl
        and "shut" in lbl
        and control_value is not None
        and not is_zero
    )
    if ("engine feed" in lbl or "fuel master" in lbl) and is_zero:
        return "destructive_command_blocked"
    lbl_cut = bool(
        re.search(
            r"\b(?:fuel|engine|throttle)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown)\b|\bthrottle\s*-\s*off\b",
            lbl,
        )
    )
    if lbl_cut and not is_valve_open:
        return "destructive_command_blocked"
    eng = r"engine(?!\s+(?:anti[\s-]*ice|bleed|starter|crank|gen(?:erator)?|start\b))"
    fuel = r"fuel(?!\s+(?:boost|pump|transfer))"
    user_cut = bool(
        re.search(
            rf"\b(?:(?:shut|cut)[\s-]*off\s+(?:the\s+|left\s+|right\s+)?(?:{fuel}|{eng})|(?:{fuel}|{eng})\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|(?:kill|stop|shut\s*down|shutdown)\s+(?:the\s+|left\s+|right\s+)?{eng}|throttle\s+(?:to\s+)?(?:off|cut[\s-]*off|idle\s+cut[\s-]*off)|cut\s+throttle)\b",
            u,
        )
    )
    if user_cut and not is_valve_open:
        return "destructive_command_blocked"
    return ""
