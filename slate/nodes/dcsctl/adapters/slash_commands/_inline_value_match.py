def _inline_value_match(tools: tuple[Tool, ...], query: str, head: str, tail: str) -> tuple[Tool, str] | None:
    rhead, _, rval = query.rpartition(' ')
    by_r = _choose(tools, rhead) or tuple(t for t in tools if dcs_tools.matches(t.label, rhead))
    if len(by_r) == 1 and by_r[0].value_schema:
        return (by_r[0], rval)
    by_h = _choose(tools, head) or tuple(t for t in tools if dcs_tools.matches(t.label, head))
    if len(by_h) == 1 and by_h[0].value_schema:
        return (by_h[0], tail)
    return None
