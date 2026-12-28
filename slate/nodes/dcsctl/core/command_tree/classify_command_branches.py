def classify_command_branches(label: str, category: str = "") -> tuple[CommandBranchId, ...]:
    hay = f'{label} {category}'.lower()
    if not hay.strip():
        return ()
    return tuple(
        bid
        for bid, (_desc, kws) in BRANCH_SPECS.items()
        if any(kw in hay for kw in kws)
    )
