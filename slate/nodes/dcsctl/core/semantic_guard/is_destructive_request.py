def is_destructive_request(
    user_text: str, control_label: str = "", control_value: Any = None
) -> str:
    u = user_text.lower()
    lbl = control_label.lower()
    combined = f"{u} {lbl}"
    hard_stops = ("eject", "jettison", "fire ext", "cutoff release", "cut-off release")
    if any(tok in combined for tok in hard_stops):
        return "destructive_command_blocked"
    is_valve_open = (
        "fuel" in lbl
        and "valve" in lbl
        and "shut" in lbl
        and control_value not in (0, 0.0, "0", False)
    )
    lbl_cut = bool(re.search(r"\b(?:fuel|engine)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown)\b", lbl))
    if lbl_cut and not is_valve_open:
        return "destructive_command_blocked"
    eng = r"engine(?!\s+(?:anti[\s-]*ice|bleed|starter|gen(?:erator)?|start\b))"
    fuel = r"fuel(?!\s+(?:boost|pump|transfer))"
    user_cut = bool(
        re.search(
            rf"\b(?:(?:shut|cut)[\s-]*off\s+(?:the\s+|left\s+|right\s+)?(?:{fuel}|{eng})|(?:{fuel}|{eng})\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|(?:kill|shut\s*down|shutdown)\s+(?:the\s+|left\s+|right\s+)?{eng})\b",
            u,
        )
    )
    if user_cut and not is_valve_open:
        return "destructive_command_blocked"
    return ""
