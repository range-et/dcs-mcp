def list_command_branches(items: Sequence[tuple[str, str]], phase: str = "") -> list[CommandBranch]:
    counts: dict[CommandBranchId, int] = dict.fromkeys(BRANCH_SPECS, 0)
    for label, cat in items:
        for bid in classify_command_branches(label, cat):
            counts[bid] += 1
    preferred = PHASE_DEFAULT_BRANCHES.get(phase.strip().lower(), ())
    out = [
        CommandBranch(branch_id=bid, description=desc, count=counts[bid])
        for bid, (desc, _kws) in BRANCH_SPECS.items()
        if counts[bid] > 0
    ]
    out.sort(
        key=lambda b: (
            0 if b.branch_id in preferred else 1,
            preferred.index(b.branch_id) if b.branch_id in preferred else 99,
            -b.count,
            b.branch_id
        )
    )
    return out
