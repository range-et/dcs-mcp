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
    air = sorted(
        (
            (compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c)
            for c in hostiles
            if not is_ground_threat(c)
        ),
        key=lambda p: float(p[0]["range_nm"]),
    )
    sam = sorted(
        (
            (compute_bra(own_x, own_z, own_heading_deg, c.x, c.y, c.z), c)
            for c in hostiles
            if is_ground_threat(c)
        ),
        key=lambda p: float(p[0]["range_nm"]),
    )
    lines: list[str] = []
    for idx, (bra, c) in enumerate(air[: len(GROUP_CALLSIGNS)]):
        call = GROUP_CALLSIGNS[idx]
        rng = float(bra["range_nm"])
        brg = round(float(bra["bearing_deg"])) % 360
        if rng <= 5.0:
            lines.append(
                f"{call} ({c.type_name}): {bra['clock']} o'clock, {rng:.1f} NM, {int(bra['altitude_ft'])} ft."
            )
        else:
            lines.append(
                f"{call} ({c.type_name}): BRA {brg:03d} for {rng:.1f} NM, {int(bra['altitude_ft'])} ft."
            )
    if not air:
        lines.append("Air picture clean.")
    if sam:
        sam_parts = [
            f"{c.type_name} BRA {round(float(bra['bearing_deg'])) % 360:03d} for {float(bra['range_nm']):.1f} NM"
            for bra, c in sam[:3]
        ]
        lines.append("SAM/Ground (AVOID): " + "; ".join(sam_parts) + ".")
    return " ".join(lines)
