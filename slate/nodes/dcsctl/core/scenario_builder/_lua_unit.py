def _lua_unit(idx: int, uid: int, name: str, unit_type: str, skill: str, alt: float, speed: float, x: float, y: float, heading: float, gun: int = 100, armed: bool = False, parking: str = '') -> str:
    pylons = ', '.join(f'[{p}] = {{ ["CLSID"] = "{cid}" }}' for p, cid in COMBAT_PYLONS.get(unit_type, ())) if armed else ''
    park_lua = ''
    if ':' in parking:
        pk, pid = parking.split(':', 1)
        park_lua = f'["parking"] = "{pk}", ["parking_id"] = "{pid}", '
    elif parking:
        park_lua = f'["parking"] = "{parking}", '
    return f'[{idx}] = {{ ["unitId"] = {uid}, ["name"] = "{name}", ["type"] = "{unit_type}", ["skill"] = "{skill}", {park_lua}["alt"] = {alt:.1f}, ["alt_type"] = "BARO", ["speed"] = {speed:.1f}, ["x"] = {x:.2f}, ["y"] = {y:.2f}, ["heading"] = {heading:.4f}, ["payload"] = {{ ["pylons"] = {{ {pylons} }}, ["fuel"] = 3200, ["flare"] = 60, ["chaff"] = 60, ["gun"] = {gun} }} }}'
