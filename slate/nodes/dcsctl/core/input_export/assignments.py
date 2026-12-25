def assignments(source: str) -> dict[str, list[str]]:
    """Return exact combos -> command hashes; modifiers remain part of each combo.

    This is a point-in-time export, not proof of current configuration or calibration.
    """
    result: dict[str, list[str]] = defaultdict(list)
    for combos, _name, _category, command in command_rows(source):
        for combo in combos.split(";"):
            key = combo.strip()
            if key and command not in result[key]:
                result[key].append(command)
    return dict(result)
