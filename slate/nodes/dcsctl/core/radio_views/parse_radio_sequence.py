def parse_radio_sequence(steps: str) -> tuple[int, ...]:
    if not steps.strip():
        raise InvalidInputError("Radio menu steps are required (e.g. open,f5,f1 or atc).")
    raw = steps.strip().lower()
    raw_tokens = [t for t in raw.replace(",", " ").split() if t]
    expanded: list[str] = []
    for tok in raw_tokens:
        if tok in RADIO_PRESETS:
            expanded.extend(RADIO_PRESETS[tok])
        elif tok.isdigit() and 1 <= int(tok) <= 12:
            expanded.append(f"f{int(tok)}")
        else:
            expanded.append(tok)
    if len(expanded) > MAX_RADIO_STEPS:
        raise InvalidInputError(
            f"At most {MAX_RADIO_STEPS} radio menu steps are allowed per request."
        )
    ids: list[int] = []
    for tok in expanded:
        if tok not in RADIO_MENU_IDS:
            raise InvalidInputError(
                f"Unknown radio menu step: {tok}. Use open, f1..f12, back, exit, switch, or a preset (atc, awacs, tanker, ground_crew, wingman, flight, f10_other)."
            )
        ids.append(RADIO_MENU_IDS[tok])
    return tuple(ids)
