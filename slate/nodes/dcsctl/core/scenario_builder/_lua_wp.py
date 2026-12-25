def _lua_wp(  # noqa: PLR0913, PLR0917
    idx: int,
    wp_type: str,
    action: str,
    alt: float,
    speed: float,
    x: float,
    y: float,
    airdrome_id: int | None = None,
    eta: int = 0,
) -> str:
    aid = "" if airdrome_id is None else f'["airdromeId"] = {airdrome_id}, '
    eta_locked = "true" if eta == 0 else "false"
    return (
        f'[{idx}] = {{ ["type"] = "{wp_type}", ["action"] = "{action}", '
        f'["alt"] = {alt:.1f}, ["alt_type"] = "BARO", ["speed"] = {speed:.1f}, '
        f'["x"] = {x:.2f}, ["y"] = {y:.2f}, {aid}["ETA"] = {eta}, '
        f'["ETA_locked"] = {eta_locked}, ["speed_locked"] = true, '
        f'["task"] = {{ ["id"] = "ComboTask", ["params"] = {{ ["tasks"] = {{}} }} }} }}'
    )
