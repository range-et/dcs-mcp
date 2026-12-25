def _lua_group(  # noqa: PLR0913, PLR0917
    idx: int,
    gid: int,
    name: str,
    task: str,
    x: float,
    y: float,
    points_lua: str,
    units_lua: str,
) -> str:
    return (
        f'[{idx}] = {{ ["groupId"] = {gid}, ["name"] = "{name}", ["task"] = "{task}", '
        f'["communication"] = true, ["frequency"] = 251, ["modulation"] = 0, '
        f'["x"] = {x:.2f}, ["y"] = {y:.2f}, '
        f'["route"] = {{ ["points"] = {{ {points_lua} }} }}, '
        f'["units"] = {{ {units_lua} }} }}'
    )
