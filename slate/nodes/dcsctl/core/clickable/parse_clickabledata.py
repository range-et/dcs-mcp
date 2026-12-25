def parse_clickabledata(source: str) -> tuple[ClickableSwitch, ...]:
    """Extract elements['PNT_...'] switch names and hints without executing Lua."""
    seen: set[str] = set()
    out: list[ClickableSwitch] = []
    for match in _ENTRY_RE.finditer(source):
        elem, hint = match.group(1), match.group(2).strip()
        if elem not in seen:
            seen.add(elem)
            out.append(ClickableSwitch(element_name=elem, hint=hint))
    return tuple(out)
