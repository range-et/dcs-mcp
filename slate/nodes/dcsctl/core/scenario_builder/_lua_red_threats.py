def _lua_red_threats(
    target: GroundTargetKind,
    gid: int,
    uid: int,
    tx: float,
    ty: float,
    heading: float,
) -> str:
    if not target:
        return ''
    units: tuple[tuple[str, float, float], ...]
    if target == 'naval_ship':
        units = (('ALBATROS', 0.0, 0.0), ('MOLNIYA', 350.0, 200.0))
        section = 'ship'
        gname = 'Red-Surface-1'
    elif target == 'sam_site':
        units = (('Kub 1S91 str', 0.0, 0.0), ('Kub 2P25 ln', 80.0, 60.0), ('Osa 9A33 ln', -80.0, 60.0))
        section = 'vehicle'
        gname = 'Red-SAM-1'
    else:
        units = (('T-72B', 0.0, 0.0), ('BMP-2', 50.0, 30.0), ('Ural-375', 100.0, 60.0))
        section = 'vehicle'
        gname = 'Red-Armor-1'
    u_lua = ', '.join(f'[{i}] = {{ ["unitId"] = {uid + i - 1}, ["name"] = "{gname}-{i}", ["type"] = "{utype}", ["skill"] = "Average", ["x"] = {tx + dx:.2f}, ["y"] = {ty + dy:.2f}, ["heading"] = {heading:.4f} }}' for i, (utype, dx, dy) in enumerate(units, 1))
    pts = f'[1] = {{ ["type"] = "Turning Point", ["action"] = "Off Road", ["speed"] = 0, ["x"] = {tx:.2f}, ["y"] = {ty:.2f}, ["ETA"] = 0, ["ETA_locked"] = true }}'
    return f'["{section}"] = {{ ["group"] = {{ [1] = {{ ["groupId"] = {gid}, ["name"] = "{gname}", ["task"] = "Ground Nothing", ["x"] = {tx:.2f}, ["y"] = {ty:.2f}, ["route"] = {{ ["points"] = {{ {pts} }} }}, ["units"] = {{ {u_lua} }} }} }} }}, '
