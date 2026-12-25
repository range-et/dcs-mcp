def _choose(tools: tuple[Tool, ...], text: str) -> tuple[Tool, ...]:
    if text.isdigit() and 1 <= int(text) <= len(tools):
        return (tools[int(text) - 1],)
    exact = tuple(t for t in tools if text.lower() in (t.label.lower(), dcs_tools.command_id(t)))
    if exact:
        return exact
    # Options are derived from catalogue labels; no dictionary of user phrases.
    suffix = (
        tuple(
            t
            for t in tools
            if dcs_tools.words(t.label)[-len(dcs_tools.words(text)) :] == dcs_tools.words(text)
        )
        if dcs_tools.words(text)
        else ()
    )
    available = tuple(t for t in suffix if not dcs_tools.describe(t)["unavailable"])
    return available or suffix
