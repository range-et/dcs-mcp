def resolve_branch_id(branch: str) -> CommandBranchId | None:
    norm = re.sub(r'[\s/-]+', '_', branch.strip().lower()).strip('_')
    if not norm:
        return None
    for bid in BRANCH_SPECS:
        if norm == bid:
            return bid
    if norm in BRANCH_ALIASES:
        return BRANCH_ALIASES[norm]
    for alias, bid in BRANCH_ALIASES.items():
        if alias in norm:
            return bid
    return None
