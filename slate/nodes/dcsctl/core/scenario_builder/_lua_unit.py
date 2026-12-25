def _lua_unit(  # noqa: PLR0913, PLR0917
    idx: int,
    uid: int,
    name: str,
    unit_type: str,
    skill: str,
    alt: float,
    speed: float,
    x: float,
    y: float,
    heading: float,
) -> str:
    return (
        f'[{idx}] = {{ ["unitId"] = {uid}, ["name"] = "{name}", ["type"] = "{unit_type}", '
        f'["skill"] = "{skill}", ["alt"] = {alt:.1f}, ["alt_type"] = "BARO", '
        f'["speed"] = {speed:.1f}, ["x"] = {x:.2f}, ["y"] = {y:.2f}, '
        f'["heading"] = {heading:.4f}, ["payload"] = {{ ["pylons"] = {{}}, '
        f'["fuel"] = 3200, ["flare"] = 60, ["chaff"] = 60, ["gun"] = 100 }} }}'
    )
