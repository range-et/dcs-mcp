def _lua_carrier_group(
    carrier_type: str,
    gid: int,
    uid: int,
    x: float,
    y: float,
    heading: float,
    speed: float = 12.85,
) -> str:
    nx = x + math.cos(heading) * 30000.0
    ny = y + math.sin(heading) * 30000.0
    return f'["ship"] = {{ ["group"] = {{ [1] = {{ ["groupId"] = {gid}, ["name"] = "Carrier-1", ["task"] = "Ground Nothing", ["x"] = {x:.2f}, ["y"] = {y:.2f}, ["route"] = {{ ["points"] = {{ [1] = {{ ["type"] = "Turning Point", ["action"] = "Turning Point", ["speed"] = {speed:.2f}, ["x"] = {x:.2f}, ["y"] = {y:.2f}, ["ETA"] = 0, ["ETA_locked"] = true, ["speed_locked"] = true }}, [2] = {{ ["type"] = "Turning Point", ["action"] = "Turning Point", ["speed"] = {speed:.2f}, ["x"] = {nx:.2f}, ["y"] = {ny:.2f}, ["ETA"] = 2300, ["ETA_locked"] = false, ["speed_locked"] = true }} }} }}, ["units"] = {{ [1] = {{ ["unitId"] = {uid}, ["name"] = "Carrier-1-1", ["type"] = "{carrier_type}", ["skill"] = "High", ["x"] = {x:.2f}, ["y"] = {y:.2f}, ["heading"] = {heading:.4f}, ["frequency"] = 127500000, ["modulation"] = 0 }} }} }} }} }}, '
