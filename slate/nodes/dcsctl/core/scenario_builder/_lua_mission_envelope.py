def _lua_mission_envelope(
    start_t: int, px: float, py: float, blue_groups_lua: str, red_plane_lua: str
) -> str:
    return (
        "mission = {\n"
        '["version"] = 22,\n["theatre"] = "Caucasus",\n'
        f'["start_time"] = {start_t},\n'
        '["date"] = { ["Year"] = 2024, ["Month"] = 6, ["Day"] = 21 },\n'
        '["requiredModules"] = {},\n'
        '["weather"] = { ["atmosphere_type"] = 0, ["qnh"] = 760, '
        '["season"] = { ["temperature"] = 20 }, '
        '["wind"] = { ["atGround"] = { ["speed"] = 2, ["dir"] = 0 }, '
        '["at2000"] = { ["speed"] = 4, ["dir"] = 0 }, ["at8000"] = { ["speed"] = 8, ["dir"] = 0 } }, '
        '["clouds"] = { ["base"] = 3000, ["density"] = 2, ["thickness"] = 200, ["iprecptns"] = 0 }, '
        '["visibility"] = { ["distance"] = 80000 } },\n'
        '["coalition"] = {\n'
        f'["blue"] = {{ ["name"] = "blue", ["bullseye"] = {{ ["x"] = {px:.2f}, ["y"] = {py:.2f} }}, '
        f'["country"] = {{ [1] = {{ ["id"] = 2, ["name"] = "USA", '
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
