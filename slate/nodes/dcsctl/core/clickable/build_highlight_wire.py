def build_highlight_wire(
    matches: tuple[ClickableSwitch, ...], highlight_id: int = 1
) -> str:
    if not matches:
        return ''
    return validate_highlight_target(highlight_id, matches[0].element_name)
