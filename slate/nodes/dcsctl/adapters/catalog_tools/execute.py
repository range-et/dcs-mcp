def execute(
    profile: Path, aircraft: str, action: CatalogAction, stop: threading.Event, session: str
) -> str:
    matches = [
        t
        for t in inventory(profile, aircraft)
        if (t.source, t.identifier, t.interface, t.label)
        == (action.source, action.identifier, action.interface, action.label)
    ]
    if len(matches) != 1:
        raise InvalidInputError("The proposed control is no longer uniquely installed.")
    tool = matches[0]
    checked = tool.proposal({"value": action.value} if tool.value_schema else {})
    if checked != action:
        raise InvalidInputError("The proposed control arguments changed.")
    if action.source == "native":
        return native_commands.execute(
            profile, aircraft, action.identifier, True, stop, expected_session=session
        )
    if action.source in ("axis", "jester"):
        executor = (
            native_commands.execute_axis
            if action.source == "axis"
            else native_commands.execute_jester
        )
        return executor(
            profile,
            aircraft,
            action.identifier,
            float(str(action.value)),
            True,
            stop,
            expected_session=session,
        )
    result = catalog_actions.execute(
        profile,
        aircraft,
        action.identifier,
        action.interface,
        cast(str | int, action.value),
        True,
        stop,
        expected_session=session,
    )
    return f"{action.label}: {result['verification']}."
