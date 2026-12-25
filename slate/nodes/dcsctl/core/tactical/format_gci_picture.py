def format_gci_picture(
    contacts: tuple[TacticalContact, ...],
    own_coalition: int,
    own_x: float,
    own_z: float,
    own_heading_deg: float,
) -> str:
    hostiles = [
        c
        for c in contacts
        if own_coalition in (1, 2)
        and c.coalition in (1, 2)
        and c.coalition != own_coalition
    ]
    if not hostiles:
        return "Picture clean; no radar-detected hostiles."
    ranked = [
        (compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c)
        for c in hostiles
    ]
    ranked.sort(key=lambda pair: float(pair[0]["range_nm"]))
    lines: list[str] = []
    for idx, (bra, c) in enumerate(ranked[: len(GROUP_CALLSIGNS)]):
        call = GROUP_CALLSIGNS[idx]
        rng = float(bra["range_nm"])
        if rng <= 5.0:
            lines.append(
                f"{call} ({c.type_name}): {bra['clock']} o'clock, {rng:.1f} NM, {int(bra['altitude_ft'])} ft."
            )
        else:
            lines.append(
                f"{call} ({c.type_name}): BRA {round(float(bra['bearing_deg'])):03d} for {rng:.1f} NM, {int(bra['altitude_ft'])} ft."
            )
    return " ".join(lines)
