def _lua_mission_envelope(
    start_t: int,
    px: float,
    py: float,
    blue_groups_lua: str,
    red_plane_lua: str,
    weather_lua: str = "",
    blue_ship_lua: str = "",
) -> str:
    w_lua = weather_lua or _lua_weather("clear", 0)
    return (
        "mission = {\n"
        '["version"] = 22,\n["theatre"] = "Caucasus",\n'
        f'["start_time"] = {start_t},\n'
        '["date"] = { ["Year"] = 2024, ["Month"] = 6, ["Day"] = 21 },\n'
        '["forcedOptions"] = {},\n'
        '["requiredModules"] = {},\n'
        f"{w_lua}\n"
        '["coalition"] = {\n'
        f'["blue"] = {{ ["name"] = "blue", ["bullseye"] = {{ ["x"] = {px:.2f}, ["y"] = {py:.2f} }}, '
        f'["country"] = {{ [1] = {{ ["id"] = 2, ["name"] = "USA", {blue_ship_lua}'
        f'["plane"] = {{ ["group"] = {{ {blue_groups_lua} }} }} }} }} }},\n'
        f'["red"] = {{ ["name"] = "red", ["bullseye"] = {{ ["x"] = {px:.2f}, ["y"] = {py:.2f} }}, '
        f'["country"] = {{ [1] = {{ ["id"] = 0, ["name"] = "Russia", {red_plane_lua} }} }} }},\n'
        '["neutrals"] = { ["name"] = "neutrals", ["bullseye"] = { ["x"] = 0, ["y"] = 0 }, '
        '["country"] = {} }\n},\n'
        '["trig"] = { ["actions"] = {}, ["conditions"] = {}, ["custom"] = {}, '
        '["customStartup"] = {}, ["events"] = {}, ["flag"] = {}, ["func"] = {}, ["funcStartup"] = {} },\n'
        '["trigrules"] = {},\n'
        '["result"] = { ["total"] = 0, '
        '["offline"] = { ["conditions"] = {}, ["actions"] = {}, ["func"] = {} }, '
        '["blue"] = { ["conditions"] = {}, ["actions"] = {}, ["func"] = {} }, '
        '["red"] = { ["conditions"] = {}, ["actions"] = {}, ["func"] = {} } },\n'
        '["descriptionText"] = "DictKey_descriptionText_1",\n'
        '["sortie"] = "DictKey_sortie_1"\n}\n'
    )
