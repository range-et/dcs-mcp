-- SPDX-License-Identifier: GPL-3.0-or-later
-- dcsctl bridge hook (protocol 1). Installed by `dcsctl bridge install` into
-- <Saved Games>\DCS\Scripts\Hooks\. It runs in DCS's GUI hook environment and only:
--   * writes lifecycle status to <Saved Games>\DCS\dcsctl\status.txt (key=value lines);
--   * reads one request line from <Saved Games>\DCS\dcsctl\request.txt and deletes it.
-- Wire: "1 <session> <sequence> <real_time> <command>\n", at most 256 bytes, TTL 5s.
-- Commands include lifecycle, verified gear, catalogue-bound keys/axes and Jester.
-- Screenshot names: [A-Za-z0-9_-]{1,40}. Request text is never evaluated.
-- Runtime API (DCS install API\Sim_ControlAPI.md): setUserCallbacks,
-- setPause, exitProcess, makeScreenShot, isMultiplayer, getMissionName, getModelTime,
-- getRealTime, Export.LoGetSelfData, Export.LoSetCommand, Export.LoIsOwnshipExportAllowed.
-- Catalogue extraction also uses the version-dependent internal Input.Data API.

local api = Sim or DCS
local dir = lfs.writedir() .. "dcsctl\\"
lfs.mkdir(dir)
local status_path = dir .. "status.txt"
local request_path = dir .. "request.txt"
local boot = tostring(os.time()) .. "-" .. tostring(math.floor(api.getRealTime() * 1000))
local generation = 0
local state = { phase = "menu", mission = "", aircraft = "", last = "started", seq = 0,
  session = boot .. "-0", request_seq = 0 }
local next_poll = 0

local function clean(v)
  return (tostring(v or ""):gsub("[\r\n=]", " "))
end

local function finite(v)
  return type(v) == "number" and v == v and v > -math.huge and v < math.huge
end

local fc3 = {['F-15C']='F-15C', ['A-10A']='a-10a', ['Su-25']='su-25', ['Su-25T']='su-25T',
  ['Su-27']='su-27', ['Su-33']='su-33', ['J-11A']='J-11A', ['MiG-29A']='mig-29',
  ['MiG-29G']='mig-29g', ['MiG-29S']='mig-29c'}

local function gear_observation()
  if state.phase ~= "simulation" or not Export or not Export.LoGetSelfData
      or not Export.LoSetCommand or not Export.LoIsOwnshipExportAllowed
      or not Export.LoGetMechInfo or not Export.LoGetIndicatedAirSpeed
      or not Export.LoGetAltitudeAboveGroundLevel then return nil end
  if not Export.LoIsOwnshipExportAllowed() then return nil end
  local data = Export.LoGetSelfData()
  if not data or not fc3[data.Name] then return nil end
  local mech = Export.LoGetMechInfo()
  local gear = mech and mech.gear
  local speed = Export.LoGetIndicatedAirSpeed()
  local agl = Export.LoGetAltitudeAboveGroundLevel()
  if not gear or not finite(gear.value) or gear.value < 0 or gear.value > 1
      or not finite(speed) or speed < 0 or not finite(agl) then return nil end
  return {aircraft=data.Name, position=gear.value, status=gear.status, speed=speed, agl=agl}
end

-- Native binding catalogue: the same resolved commands used by DCS Controls.
-- Input.Data is a version-dependent internal interface; never execute request text.
local binding_catalogues = {}
local native_profiles = {}
for aircraft, profile in pairs(fc3) do native_profiles[aircraft] = profile end
native_profiles['P-51D'] = 'P-51D'
native_profiles['P-51D-30-NA'] = 'P-51D'
native_profiles['TF-51D'] = 'TF-51D'
native_profiles['F-14B'] = 'F-14'
native_profiles['F-14A-135-GR'] = 'F-14'
native_profiles['F-14BU'] = 'F-14BU'
local release = nil
local function field(v)
  if type(v) == 'table' then v = table.concat(v, ', ') end
  return tostring(v or ''):gsub('[\t\r\n]', ' ')
end
local function valid_action(n)
  return n == nil or (finite(n) and n > 0 and n <= 20000 and n == math.floor(n))
end
local function binding_reason(c)
  if c.disabled then return 'disabled binding' end
  if c.cockpit_device_id ~= nil then return 'requires cockpit device adapter' end
  if not c.down and not c.pressed then return 'no press command' end
  if not valid_action(c.down) or not valid_action(c.pressed) or not valid_action(c.up) then
    return 'unsupported command identifier'
  end
  for _, k in ipairs({'value_down','value_pressed','value_up'}) do
    if c[k] ~= nil and (not finite(c[k]) or math.abs(c[k]) > 1) then return 'invalid value' end
  end
  -- Keep the verified gear adapter as the only route to these commands.
  if c.down == 68 or c.down == 430 or c.down == 431 then return 'use gear up or gear down' end
  return ''
end
local function export_catalogue(aircraft)
  if not native_profiles[aircraft] then error('unsupported catalogue aircraft') end
  local input = require('Input.Data') -- fixed DCS-owned module, never request-supplied
  local profile = input.getProfileNameByUnitName(native_profiles[aircraft])
  if not profile then
    -- Mirrors AdjustControlsDialog.loadProfiles_; only populate the read-side cache.
    local database = require('Input.ProfileDatabase')
    local profile_api = DCS or api
    input.initialize(lfs.writedir() .. 'Config/Input/', './Config/Input/')
    for _, info in ipairs(database.createDefaultProfilesSet('./Config/Input/',
        profile_api.getInputProfiles())) do input.createProfile(info) end
    profile = input.getProfileNameByUnitName(native_profiles[aircraft])
  end
  if not profile then error('aircraft input profile unavailable') end
  local commands = input.getProfileKeyCommands(profile)
  if #commands == 0 or #commands > 5000 then error('invalid catalogue size') end
  local catalog = {}
  local f = assert(io.open(dir .. 'catalog-' .. aircraft .. '.tsv.tmp', 'w'))
  f:write('1\t',state.session,'\t',aircraft,'\n')
  for _, c in ipairs(commands) do
    if type(c.hash) == 'string' and #c.hash <= 160 and c.hash:match('^[%w_%.%-]+$') then
      catalog[c.hash] = c
      f:write(field(c.hash),'\t',field(c.name),'\t',field(c.category),'\t',binding_reason(c),'\n')
    end
  end
  for _, c in ipairs(input.getProfileAxisCommands(profile)) do
    local reason = ''
    if c.cockpit_device_id ~= nil or not valid_action(c.action) or not c.action then
      reason = 'requires cockpit device axis adapter'
    end
    catalog['axis_' .. c.hash] = {axis=true,action=c.action,reason=reason}
    f:write('axis_',field(c.hash),'\t',field(c.name),'\t',field(c.category),
      '\t',reason,'\n')
  end
  -- Documented global flight axes are available without a physical joystick.
  -- Read in the installed Scripts/Export.lua: values are -1..1, thrust is inverted.
  local flight_axes = {'Pitch','Roll','Rudder','Throttle Both','Throttle Left','Throttle Right'}
  for i, name in ipairs(flight_axes) do
    local action = 2000+i
    local hash = 'axis_a' .. action .. 'cdnil'
    if not catalog[hash] then
      catalog[hash] = {axis=true,action=action,reason=''}
      f:write(hash,'\t',name,'\tDocumented flight axis\t\n')
    end
  end
  f:close()
  local path = dir .. 'catalog-' .. aircraft .. '.tsv'
  os.remove(path)
  assert(os.rename(path .. '.tmp',path))
  binding_catalogues[aircraft] = catalog
end
local function binding_live()
  local data = Export and Export.LoGetSelfData and Export.LoGetSelfData()
  if state.phase ~= 'simulation' or api.isMultiplayer() or api.getPause()
      or not data or not native_profiles[data.Name] or not Export.LoSetCommand
      or not Export.LoIsOwnshipExportAllowed or not Export.LoIsOwnshipExportAllowed() then
    error('native command unavailable')
  end
  return data.Name
end
local function send_binding(hash)
  local aircraft = binding_live()
  local catalogue = binding_catalogues[aircraft]
  local c = catalogue and catalogue[hash]
  if not c or c.axis or binding_reason(c) ~= '' or release then error('binding unavailable or busy') end
  -- Register release BEFORE the press so an exception cannot leave it untracked.
  if c.up then release = {command=c.up,value=c.value_up,session=state.session,
    aircraft=aircraft,at=api.getRealTime()+0.2,hash=hash,seq=state.request_seq} end
  if c.down then Export.LoSetCommand(c.down,c.value_down)
  else Export.LoSetCommand(c.pressed,c.value_pressed) end
  state.last = 'bind ' .. hash .. (c.up and ' pending release' or ' sent')
end
local function send_axis(arg)
  local hash, value = arg:match('^(axis_[%w_%.%-]+)_(%-?[%d%.]+)$')
  value = tonumber(value)
  local aircraft = binding_live()
  local catalogue = binding_catalogues[aircraft]
  local c = catalogue and catalogue[hash]
  if not c or not c.axis or c.reason ~= '' or not finite(value) or math.abs(value) > 1 then
    error('axis command unavailable or out of range')
  end
  Export.LoSetCommand(c.action,value)
  state.last = 'axis ' .. arg .. ' sent'
end
local function release_binding()
  if not release or api.getRealTime() < release.at then return end
  local r = release
  release = nil
  local data = Export and Export.LoGetSelfData and Export.LoGetSelfData()
  if state.session ~= r.session or not data or data.Name ~= r.aircraft then
    state.last = 'binding release abandoned: aircraft session changed'
    return
  end
  local ok = pcall(Export.LoSetCommand,r.command,r.value)
  if state.request_seq == r.seq then
    state.last = ok and ('bind ' .. r.hash .. ' sent and released') or 'binding release failed'
  end
end

local function write_status()
  state.seq = state.seq + 1
  local f = io.open(status_path .. ".tmp", "w")
  if not f then return end
  f:write("seq=", state.seq, "\n", "phase=", state.phase, "\n")
  f:write("protocol=1\nsession=", state.session, "\nrequest_seq=", state.request_seq, "\n")
  f:write("mission=", clean(state.mission), "\n", "aircraft=", clean(state.aircraft), "\n")
  f:write("last=", clean(state.last), "\n", "multiplayer=", tostring(api.isMultiplayer()), "\n")
  f:write("paused=", tostring(api.getPause()), "\n")
  f:write("model_time=", string.format("%.1f", api.getModelTime()), "\n")
  f:write("real_time=", string.format("%.1f", api.getRealTime()), "\n")
  local ok, gear = pcall(gear_observation)
  if ok and gear then
    f:write("gear_capability=",gear.aircraft,"-v1\ngear_position=", gear.position, "\n")
    f:write("gear_status=", clean(gear.status), "\ngear_ias_mps=", gear.speed,
      "\ngear_agl_m=", gear.agl, "\n")
  end
  f:close()
  os.remove(status_path)
  os.rename(status_path .. ".tmp", status_path)
end

local function poll()
  local f = io.open(request_path, "r")
  if not f then return end
  local line = f:read(257) or ""
  f:close()
  os.remove(request_path)
  local ver, session, seq, issued, cmd, arg = line:match(
    "^(%d+) ([%w%-]+) (%d+) ([%d%.]+) ([%w_]+) ?([%w_%.%-]*)\n$")
  seq, issued = tonumber(seq), tonumber(issued)
  local now = api.getRealTime()
  if #line > 256 or ver ~= "1" or session ~= state.session or not seq or not issued
      or seq <= state.request_seq or seq > 2147483647 or issued > now + 1 or now - issued > 5 then
    state.last = "rejected: invalid, replayed or expired request"
    return
  end
  state.request_seq = seq
  if cmd == "quit" and arg == "" then
    state.last = "quit accepted"
    write_status()
    api.exitProcess()
  elseif (cmd == "unpause" or cmd == "pause") and arg == "" then
    if api.isMultiplayer() then
      state.last = "rejected: multiplayer"
    else
      api.setPause(cmd == "pause")
      state.last = cmd .. " accepted"
    end
  elseif cmd == "shot" and arg:match("^[%w_%-]+$") and #arg <= 40 then
    api.makeScreenShot(arg)
    state.last = "shot " .. arg
  elseif cmd == "gear" and (arg == "up" or arg == "down") then
    local gear = gear_observation()
    if api.isMultiplayer() or api.getPause() or not gear then
      state.last = "rejected: landing gear unavailable"
    elseif arg == "down" and gear.speed > 128.6 then
      state.last = "rejected: gear extension above test speed limit"
    elseif arg == "up" and gear.agl < 5 then
      state.last = "rejected: gear retraction near ground"
    else
      local target = arg == "up" and 0 or 1
      if math.abs(gear.position - target) > 0.01 then
        -- Explicit commands documented in Scripts/Export.lua; never toggle 68.
        Export.LoSetCommand(arg == "up" and 430 or 431)
      end
      state.last = "gear " .. arg .. " accepted"
    end
  elseif cmd == "catalog" and native_profiles[arg] then
    export_catalogue(arg)
    state.last = "catalog " .. arg .. " ready"
  elseif cmd == "jester" then
    local number, value = arg:match("^(%d+)_(%-?[%d%.]+)$")
    number, value = tonumber(number), tonumber(value)
    local data = Export and Export.LoGetSelfData and Export.LoGetSelfData()
    local f14 = data and (data.Name == 'F-14B' or data.Name == 'F-14A-135-GR' or data.Name == 'F-14BU')
    local known = number and ((number >= 10000 and number <= 10035)
      or (number >= 10080 and number <= 10088)
      or (data and data.Name == 'F-14BU' and number >= 10036 and number <= 10047))
    if state.phase ~= 'simulation' or api.isMultiplayer() or api.getPause() or not f14
        or not known or not finite(value) or math.abs(value) > 1 or (number == 10047 and value < 0)
        or not Export.LoSetCommand or not Export.LoIsOwnshipExportAllowed
        or not Export.LoIsOwnshipExportAllowed() then error('Jester command unavailable') end
    Export.LoSetCommand(number, value)
    state.last = 'jester ' .. arg .. ' sent'
  elseif cmd == "bind" then
    send_binding(arg)
  elseif cmd == "axis" then
    send_axis(arg)
  elseif cmd == "navlights" and arg == "" then
    local data = Export and Export.LoGetSelfData and Export.LoGetSelfData()
    if api.isMultiplayer() or api.getPause() or not data or data.Name ~= "F-15C"
        or not Export.LoSetCommand or not Export.LoIsOwnshipExportAllowed
        or not Export.LoIsOwnshipExportAllowed() then
      state.last = "rejected: navigation lights unavailable"
    else
      -- iCommandPlaneLightsOnOff, verified against the installed aircraft binding.
      -- A one-shot toggle, never a held control and never retried by the hook.
      Export.LoSetCommand(175)
      state.last = "navlights accepted"
    end
  else
    state.last = "rejected: unknown request"
  end
  write_status()
end

local cb = {}
function cb.onSimulationFrame()
  local now = api.getRealTime()
  if state.phase == "simulation" then
    local ok, data = pcall(function()
      return Export and Export.LoGetSelfData and Export.LoGetSelfData()
    end)
    local aircraft = ok and type(data) == "table" and data.Name or ""
    if aircraft ~= state.aircraft then
      if state.aircraft ~= "" then
        generation = generation + 1
        state.session = boot .. "-" .. tostring(generation)
        state.request_seq = 0
        binding_catalogues = {}
        release = nil
      end
      state.aircraft = aircraft
      write_status()
    end
  end
  pcall(release_binding)
  if now < next_poll then return end
  next_poll = now + 0.5
  local ok, err = pcall(poll)
  if not ok then state.last = "request failed: " .. clean(err):sub(1,160) end
  write_status()
end
function cb.onMissionLoadBegin()
  binding_catalogues = {}
  release = nil
  generation = generation + 1
  state.session = boot .. "-" .. tostring(generation)
  state.request_seq = 0
  state.aircraft = ""
  state.phase = "loading"
  next_poll = 0
  write_status()
end
function cb.onMissionLoadEnd() state.phase = "loaded"; state.mission = api.getMissionName(); write_status() end
function cb.onSimulationStart() state.phase = "simulation"; write_status() end
function cb.onSimulationStop() state.phase = "menu"; state.aircraft = ""; write_status() end
api.setUserCallbacks(cb)
write_status()
