def resolve_view_command(name: str) -> tuple[int, str]:
    key = "_".join(name.strip().lower().replace("-", " ").split())
    if key not in DESKTOP_VIEW_COMMANDS:
        avail = ", ".join(
            sorted(
                k
                for k in DESKTOP_VIEW_COMMANDS
                if not k.startswith("f") or k in {"free_cam", "flyby"}
            )
        )
        raise InvalidInputError(f"Unknown desktop view command: {name!r}. Available: {avail}.")
    return DESKTOP_VIEW_COMMANDS[key]
