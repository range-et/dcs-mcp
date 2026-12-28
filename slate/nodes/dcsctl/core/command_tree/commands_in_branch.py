def commands_in_branch(items: Sequence[Any], branch: str, limit: int = 24) -> tuple[CommandBranchId | None, list[Any]]:
    bid = resolve_branch_id(branch)
    if bid is None:
        return None, []
    cap = max(1, int(limit))
    out: list[Any] = []
    for item in items:
        lbl = str(item.get('label', '')) if isinstance(item, dict) else str(getattr(item, 'label', ''))
        cat = str(item.get('category', '')) if isinstance(item, dict) else str(getattr(item, 'category', ''))
        if bid in classify_command_branches(lbl, cat):
            out.append(item)
        if len(out) >= cap:
            break
    return bid, out
