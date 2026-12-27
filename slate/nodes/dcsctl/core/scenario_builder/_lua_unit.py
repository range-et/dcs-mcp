def _lua_unit(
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
    gun: int = 100,
    armed: bool = False,
    parking: str = "",
    weapons_mode: str = "",
    fuel_fraction: float = 1.0,
) -> str:
    mode = weapons_mode or ("combat" if armed else "")
    pylons = ", ".join(f"[{p}] = {{ [\"CLSID\"] = \"{cid}\" }}" for p, cid in PYLON_LOADOUTS.get(mode, {}).get(unit_type, ()))
    fuel_kg = max(300, round(3200.0 * fuel_fraction))
    park_lua = ""
    if ":" in parking:
        pk, pid = parking.split(":", 1)
        park_lua = f'["parking"] = "{pk}", ["parking_id"] = "{pid}", '
    elif parking:
        park_lua = f'["parking"] = "{parking}", '
    return f'[{idx}] = {{ ["unitId"] = {uid}, ["name"] = "{name}", ["type"] = "{unit_type}", ["skill"] = "{skill}", {park_lua}["alt"] = {alt:.1f}, ["alt_type"] = "BARO", ["speed"] = {speed:.1f}, ["x"] = {x:.2f}, ["y"] = {y:.2f}, ["heading"] = {heading:.4f}, ["payload"] = {{ ["pylons"] = {{ {pylons} }}, ["fuel"] = {fuel_kg}, ["flare"] = 60, ["chaff"] = 60, ["gun"] = {gun} }} }}'
