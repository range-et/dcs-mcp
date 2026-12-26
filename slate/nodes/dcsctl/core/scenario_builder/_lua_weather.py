def _lua_weather(weather: WeatherPreset = "clear", wind_dir_deg: int = 0) -> str:
    preset, base, density, precip, wg, w2, w8, turb, fog_on, fvis, fthick, vis = WEATHER_PRESETS[weather]
    wd = wind_dir_deg % 360
    fog_b = "true" if fog_on else "false"
    return f'["weather"] = {{ ["atmosphere_type"] = 0, ["qnh"] = 760, ["season"] = {{ ["temperature"] = 20 }}, ["groundTurbulence"] = {turb}, ["wind"] = {{ ["atGround"] = {{ ["speed"] = {wg}, ["dir"] = {wd} }}, ["at2000"] = {{ ["speed"] = {w2}, ["dir"] = {wd} }}, ["at8000"] = {{ ["speed"] = {w8}, ["dir"] = {wd} }} }}, ["clouds"] = {{ ["preset"] = "{preset}", ["base"] = {base}, ["density"] = {density}, ["thickness"] = 400, ["iprecptns"] = {precip} }}, ["enable_fog"] = {fog_b}, ["fog"] = {{ ["visibility"] = {fvis}, ["thickness"] = {fthick} }}, ["visibility"] = {{ ["distance"] = {vis} }} }},'
