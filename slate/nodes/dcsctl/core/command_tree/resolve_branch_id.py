def resolve_branch_id(branch: str) -> CommandBranchId | None:
    norm = re.sub(r'[\s/-]+', '_', branch.strip().lower()).strip('_')
    if not norm:
        return None
    for bid in BRANCH_SPECS:
        if norm == bid:
            return bid
    if norm in BRANCH_ALIASES:
        return BRANCH_ALIASES[norm]
    toks = set(norm.split('_'))
    for alias, bid in BRANCH_ALIASES.items():
        if alias in toks or ('_' in alias and alias in norm):
            return bid
    return None
