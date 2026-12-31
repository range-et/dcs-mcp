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
local next_poll, next_tac_poll, next_ind_poll = 0, 0, 0
local next_ac_check = 0
local airfield_cache = nil
local menu_open = true
local last_cam_udp = -1
local cam_udp_sock = nil
local cam_udp_init_tried = false
local cam_fov_failed = false
local radio_scan_cache = nil
local station_scan_cache = nil
local weather_cache = nil
local gaze_tracks = {}
local radio_messages = {}
local radio_msg_path = dir .. "radio-messages.tsv"
local indicators_path = dir .. "indicators.txt"

local function clean(v)
  return (tostring(v or ""):gsub("[\r\n=]", " "))
end

local function clean_pipe(v)
  return (clean(v):gsub("[\t|]", " "))
end

local function json_str(v)
  return (tostring(v or ""):gsub("[%c]", " "):gsub("\\", "\\\\"):gsub('"', '\\"'))
end

local function finite(v)
  return type(v) == "number" and v == v and v > -math.huge and v < math.huge
end

local function json_num(v, fmt)
  if finite(v) then return string.format(fmt, v) end
  return "null"
end

local fc3 = {['F-15C']='F-15C', ['A-10A']='a-10a', ['Su-25']='su-25', ['Su-25T']='su-25T',
  ['Su-27']='su-27', ['Su-33']='su-33', ['J-11A']='J-11A', ['MiG-29A']='mig-29',
  ['MiG-29G']='mig-29g', ['MiG-29S']='mig-29c', ['F-5E-3_FC']='F-5E-3_FC',
  ['F-86F_FC']='F-86F_FC', ['MiG-15bis_FC']='MiG-15bis_FC'}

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
native_profiles['FA-18C_hornet'] = 'FA-18C_hornet'
native_profiles['F-16C_50'] = 'F-16C_50'
native_profiles['A-4E-C'] = 'A-4E-C'
native_profiles['F-22A'] = 'F-22A'
local releases = {}
local flight_step = nil
local radio_queue = nil
local eject_queue = nil
local carrier_track = nil
local missile_tracks = {}
local active_highlight = nil
local function clear_active_highlight()
  if not active_highlight then return end
  local hid = active_highlight.id
  active_highlight = nil
  if net and net.dostring_in then
    pcall(net.dostring_in, "mission", 'a_cockpit_remove_highlight(' .. tostring(hid) .. ')')
  end
end
local function step_highlight_expiry()
  if not active_highlight then return end
  if active_highlight.session ~= state.session or state.phase ~= "simulation"
      or api.getRealTime() >= active_highlight.expires then
    clear_active_highlight()
  end
end
local allowed_views = {
  [7]=true, [8]=true, [9]=true, [11]=true, [12]=true, [13]=true, [14]=true,
  [15]=true, [149]=true, [150]=true, [177]=true, [261]=true, [326]=true,
  [360]=true, [816]=true, [1587]=true,
}
local allowed_radio = {
  [120]=true, [179]=true, [238]=true, [267]=true, [268]=true, [269]=true, [270]=true,
  [966]=true, [967]=true, [968]=true, [969]=true, [970]=true,
  [971]=true, [972]=true, [973]=true, [974]=true, [975]=true, [976]=true,
  [977]=true, [979]=true, [980]=true,
}
local function step_radio_queue()
  if not radio_queue or api.getRealTime() < radio_queue.next_at then return end
  if state.session ~= radio_queue.session or state.phase ~= 'simulation'
      or api.isMultiplayer() or api.getPause() then
    radio_queue = nil
    return
  end
  local id = table.remove(radio_queue.ids, 1)
  if id and Export and Export.LoSetCommand then
    pcall(Export.LoSetCommand, id)
  end
  if #radio_queue.ids == 0 then
    radio_queue = nil
  else
    radio_queue.next_at = api.getRealTime() + 0.25
  end
end
local function step_eject_queue()
  if not eject_queue or api.getRealTime() < eject_queue.next_at then return end
  if state.session ~= eject_queue.session or state.phase ~= 'simulation'
      or api.isMultiplayer() or api.getPause() then
    eject_queue = nil
    return
  end
  if Export and Export.LoSetCommand then
    pcall(Export.LoSetCommand, 83)
  end
  eject_queue.remaining = eject_queue.remaining - 1
  if eject_queue.remaining <= 0 then
    eject_queue = nil
  else
    eject_queue.next_at = api.getRealTime() + 0.12
  end
end
local function field(v)
  if type(v) == 'table' then v = table.concat(v, ', ') end
  return tostring(v or ''):gsub('[\t\r\n]', ' ')
end
local function valid_action(n)
  return n == nil or (finite(n) and n > 0 and n <= 20000 and n == math.floor(n))
end
local f14_safe_categories = {
  ['Jester AI']=true, ['ACM Panel']=true, ['AFCS Control Panel']=true,
  ['DFCS Control Panel']=true, ['PDCP']=true,
  ['Stick']=true, ['Throttle']=true, ['Left sidewall']=true, ['Right Sidewall']=true,
  ['Gears, brakes, and hook']=true, ['Flight Control']=true, ['Lights']=true,
  ['Radio']=true, ['TACAN']=true, ['HSD']=true, ['ILS']=true, ['RWR']=true,
  ['VDI']=true, ['Navigation']=true, ['Electrical']=true, ['Engine Control Panel']=true,
  ['Fuelsystem Control Panel']=true, ['Cockpit Mechanics']=true, ['Spoilers']=true,
  ['Supercarrier']=true, ['Communications']=true,
}
local fa18_safe_categories = {
  ['HOTAS']=true, ['Stick']=true, ['Throttle Grip']=true, ['Sensors']=true,
  ['HUD']=true, ['Master Arm Panel']=true, ['Left Vertical Panel']=true,
  ['Right Vertical Panel']=true, ['Left Console']=true, ['Right Console']=true,
  ['Instrument Panel']=true, ['Left MDI']=true, ['Right MDI']=true,
  ['AMPCD']=true, ['UFC']=true, ['Lights']=true, ['Exterior Lights']=true,
  ['Interior Lights']=true, ['Landing Gear']=true, ['Flaps']=true,
  ['Flight Control']=true, ['Autopilot']=true, ['Weapons']=true,
  ['Countermeasures']=true, ['Communications']=true,
}
local f16_safe_categories = {
  ['HOTAS']=true, ['Stick']=true, ['Throttle Grip']=true, ['Throttle Quadrant']=true,
  ['Sensors']=true, ['HUD Control Panel']=true, ['ICP']=true, ['MFDS']=true,
  ['Instrument Panel']=true, ['Left Console']=true, ['Left Auxiliary Console']=true,
  ['Right Console']=true, ['Right Auxiliary Console']=true, ['Right Wall']=true,
  ['AVIONICS POWER Panel']=true, ['ELEC Control Panel']=true,
  ['ENG & JET START Control Panel']=true, ['EPU Control Panel']=true,
  ['Fuel Control Panel']=true, ['AIR COND Control Panel']=true,
  ['OXYGEN REGULATOR Panel']=true, ['EXT LIGHTING Control Panel']=true,
  ['Interior LIGHTING Control Panel']=true, ['Flight Control']=true,
  ['FLT CONTROL Panel']=true, ['FLCS']=true, ['MANUAL TRIM Panel']=true,
  ['CMDS Control Panel']=true, ['ECM Pod Control Panel']=true, ['RWR']=true,
  ['THREAT WARNING AUX Panel']=true, ['SNSR PWR Control Panel']=true,
  ['IFF Control Panel']=true, ['ANT SEL Panel']=true, ['AUDIO 1 Control Panel']=true,
  ['AUDIO 2 Control Panel']=true, ['UHF Backup Control Panel']=true,
  ['TEST Switch Panel']=true, ['Systems']=true, ['Communications']=true,
}
local a4e_safe_categories = {
  ['AFCS Control Panel']=true, ['AN/APG-53A Radar']=true,
  ['AN/APG-53A Radar Indicator']=true, ['AN/APN-141 Radar Altimeter']=true,
  ['AN/APN-153 Doppler Navigation Radar']=true, ['AN/APR-25 RHWS (ECM)']=true,
  ['AN/ARA-63 MCL (ICLS)']=true, ['AN/ARC-51A UHF Radio']=true,
  ['AN/ARN-52 TACAN']=true, ['AN/ASN-41 Navigation Computer']=true,
  ['AN/ALE-29A Chaff Dispensing System']=true, ['APC Control Panel']=true,
  ['Armament Panel']=true, ['AWE-1 Aircraft Weapons Release System']=true,
  ['Control Stick']=true, ['Exterior Lights Panel']=true, ['Flight Control']=true,
  ['Gunsight Panel']=true, ['HOTAS']=true, ['Instrument Panel']=true,
  ['Interior Lights Panel']=true, ['Landing Gear']=true,
  ['Miscellaneous Switches Panel']=true, ['Sensors']=true, ['Stick']=true,
  ['Systems']=true, ['Throttle Grip']=true, ['Throttle Panel']=true,
  ['Weapons']=true,
}
local p51_safe_categories = {
  ['Electrical System']=true, ['Engine Control']=true, ['Exterior Lights']=true,
  ['Flight Control']=true, ['Front Dash']=true, ['Fuel System']=true,
  ['Interior Lights']=true, ['Landing Gear']=true, ['Left Switch Panel']=true,
  ['Right Switch Panel']=true, ['Systems']=true,
}
local f22_safe_categories = {
  ['F-22A HOTAS']=true, ['F-22A ICP']=true, ['F-22A MFD Center']=true,
  ['F-22A MFD Left']=true, ['F-22A MFD Right']=true, ['F-22A PMFD']=true,
  ['F-22A Systems']=true, ['External Lights']=true, ['Flight Control']=true,
  ['Sensors']=true, ['Systems']=true, ['Modes']=true, ['Countermeasures']=true,
}
local unsafe_categories = {['Emergency']=true, ['Debug']=true}
local function has_safe_category(c, allowed)
  local cat = c.category
  if type(cat) == 'string' then return not unsafe_categories[cat] and allowed[cat] == true end
  if type(cat) == 'table' then
    local matched = false
    for _, item in ipairs(cat) do
      if type(item) == 'string' then
        if unsafe_categories[item] then return false end
        if allowed[item] == true then matched = true end
      end
    end
    return matched
  end
  return false
end
local function is_destructive_name(name)
  if type(name) ~= 'string' then return true end
  local low = name:lower()
  -- Clickable device binds matching destructive keywords remain permanently gated at the hook
  -- (requiring DCS-BIOS or global LoSetCommand + Repeat-Call Guard in Python) as defense-in-depth.
  local is_eject = low:find('%f[%a]eject') ~= nil
    and low:find('safety', 1, true) == nil
    and low:find('safe/armed', 1, true) == nil
    and low:find('arm ejection', 1, true) == nil
  local is_shut = low:find('shutoff', 1, true) ~= nil
    or low:find('shut off', 1, true) ~= nil
    or low:find('shut-off', 1, true) ~= nil
  if is_shut and low:find('valve', 1, true) ~= nil and low:find('open', 1, true) ~= nil then
    is_shut = false
  end
  return is_eject
    or is_shut
    or low:find('jettison', 1, true) ~= nil
    or low:find('cutoff', 1, true) ~= nil
    or low:find('cut off', 1, true) ~= nil
    or low:find('cut-off', 1, true) ~= nil
    or low:find('fire ext', 1, true) ~= nil
end
local f14_oneshot = {
  ['Flaps Up']=true, ['Flaps Down']=true, ['Gears Up']=true, ['Gears Down']=true,
  ['Catapult Salute']=true, ['Nose strut kneel']=true, ['Nose strut extend']=true,
  ['Toggle Auto Throttle']=true, ['Auto Start']=true,
  ['Master arm on']=true, ['Master arm off']=true,
  ['Master arm on and cover open']=true, ['Master arm off and cover close']=true,
  ['Radar - STT Lock Enemy Ahead']=true, ['Radar - STT Lock Ahead']=true,
  ['Radar - STT Lock Friendly Ahead']=true, ['Radar - Break Lock']=true,
  ['Radar - Toggle PD-STT or P-STT']=true, ['Radar - TWS Mode']=true,
  ['Radar - RWS Mode']=true, ['Radar - VSL High']=true, ['Radar - VSL Low']=true,
  ['Radar - Range Auto']=true, ['Radar - Range 25']=true, ['Radar - Range 50']=true,
  ['Radar - Range 100']=true, ['Radar - Range 200']=true, ['Radar - Range 400']=true,
  ['Radar - Ground Stabilize']=true, ['Radar - Aircraft Stabilize']=true,
  ['Radar - Collision Steering (CLSN)']=true,
  ['Nav - Set Steerpoint SP 1']=true, ['Nav - Set Steerpoint SP 2']=true,
  ['Nav - Set Steerpoint SP 3']=true, ['Nav - Set Steerpoint Fixed Point']=true,
  ['Nav - Set Steerpoint Initial Point']=true, ['Nav - Set Steerpoint Surface Target']=true,
  ['Nav - Set Steerpoint Home Base']=true, ['Nav - Set Steerpoint Man']=true,
  ['Check']=true, ['Loud and Clear']=true,
}
local f14_momentary = {
  ['Target designate fwd / PAL']=true, ['Target designate up / VSL HI']=true,
  ['Target designate down / VSL LO']=true, ['PLM button']=true,
}
local fa18_oneshot = {
  ['FLAP Switch - AUTO']=true, ['FLAP Switch - HALF']=true, ['FLAP Switch - FULL']=true,
  ['Master Arm Switch - ARM']=true, ['Master Arm Switch - SAFE']=true,
  ['Arresting Hook Handle - Up']=true, ['Arresting Hook Handle - Down']=true,
  ['HOOK BYPASS Switch - CARRIER']=true, ['Anti Skid Switch - ON']=true,
  ['Anti Skid Switch - OFF']=true, ['Catapult Salute']=true, ['Pilot Salute']=true,
}
local fa18_momentary = {
  ['Throttle Designator Controller - Depress']=true,
  ['Undesignate/Nose Wheel Steer Switch']=true,
  ['Sensor Control Switch - Fwd']=true, ['Sensor Control Switch - Aft']=true,
  ['Sensor Control Switch - Left']=true, ['Sensor Control Switch - Right']=true,
  ['Sensor Control Switch - Depress']=true, ['Cage/Uncage Button']=true,
  ['Select AMRAAM']=true, ['Select Sparrow']=true,
  ['Select Sidewinder']=true, ['Select Gun']=true,
}
local f16_oneshot = {
  ['LG Handle - UP']=true, ['LG Handle - DN']=true,
  ['MASTER ARM Switch - MASTER ARM']=true, ['MASTER ARM Switch - OFF']=true,
  ['MAIN PWR Switch - MAIN PWR']=true, ['MAIN PWR Switch - BATT']=true,
  ['MAIN PWR Switch - OFF']=true, ['JFS Switch - START 1 / OFF']=true,
  ['JFS Switch - START 2 / OFF']=true,
  ['DOGFIGHT/Missile Override Switch - DOGFIGHT']=true,
  ['DOGFIGHT/Missile Override Switch - CENTER']=true,
  ['DOGFIGHT/Missile Override Switch - MISSILE OVERRIDE']=true,
  ['SPD BRK Switch - Fwd/RETRACT']=true,
  ['Canopy - OPEN/CLOSE']=true, ['Canopy Handle - DOWN']=true,
  ['Canopy Handle - UP']=true, ['Throttle - IDLE']=true,
}
local f16_momentary = {
  ['ICP Master Mode Button - A-A']=true, ['ICP Master Mode Button - A-G']=true,
  ['SPD BRK Switch - Aft/EXTEND (Momentary)']=true,
  ['ICP Enter Button - ENTR']=true, ['ICP Recall Button - RCL']=true,
}
local function reviewed_device_binding(c, aircraft)
  local p51 = aircraft == 'P-51D' or aircraft == 'P-51D-30-NA' or aircraft == 'TF-51D'
  local f14 = aircraft == 'F-14B' or aircraft == 'F-14A-135-GR' or aircraft == 'F-14BU'
  local fa18 = aircraft == 'FA-18C_hornet'
  local f16 = aircraft == 'F-16C_50'
  local a4e = aircraft == 'A-4E-C'
  local f22 = aircraft == 'F-22A'
  local name = c.name
  local base = finite(c.cockpit_device_id) and c.cockpit_device_id >= 1
    and c.cockpit_device_id <= 255 and c.cockpit_device_id == math.floor(c.cockpit_device_id)
    and finite(c.down) and c.down >= 3000 and c.down <= 3999
    and c.down == math.floor(c.down) and finite(c.value_down) and not c.pressed
  if not base then return false end
  local oneshot_ok = not c.up
  local momentary_ok = finite(c.up) and c.up >= 3000 and c.up <= 3999
    and c.up == math.floor(c.up) and finite(c.value_up)
  local explicit_oneshot = (p51 and (name == 'Flaps Up' or name == 'Flaps Down'
      or name == 'Landing Gear Up' or name == 'Landing Gear Down'))
    or (f14 and f14_oneshot[name]) or (fa18 and fa18_oneshot[name])
    or (f16 and f16_oneshot[name])
  if explicit_oneshot then return oneshot_ok end
  if (f14 and f14_momentary[name]) or (fa18 and fa18_momentary[name])
    or (f16 and f16_momentary[name]) then return momentary_ok end
  if is_destructive_name(name) then return false end
  local in_family = (f14 and has_safe_category(c, f14_safe_categories))
    or (fa18 and has_safe_category(c, fa18_safe_categories))
    or (f16 and has_safe_category(c, f16_safe_categories))
    or (a4e and has_safe_category(c, a4e_safe_categories))
    or (f22 and has_safe_category(c, f22_safe_categories))
    or (p51 and has_safe_category(c, p51_safe_categories))
  return in_family and (oneshot_ok or momentary_ok)
end
local function binding_reason(c, aircraft)
  if c.disabled then return 'disabled binding' end
  if c.cockpit_device_id ~= nil and not reviewed_device_binding(c, aircraft) then
    return 'requires cockpit device adapter'
  end
  if not c.down and not c.pressed then return 'no press command' end
  if not valid_action(c.down) or not valid_action(c.pressed) or not valid_action(c.up) then
    return 'unsupported command identifier'
  end
  for _, k in ipairs({'value_down','value_pressed','value_up'}) do
    if c[k] ~= nil and (not finite(c[k]) or math.abs(c[k]) > 1) then return 'invalid value' end
  end
  -- Keep the verified FC3 gear adapter for FC3 explicit gear (430/431) and never allow toggle 68;
  -- clickable aircraft lack FC3 gear_capability and use explicit 430/431 or BIOS directly.
  if c.down == 68 or (fc3[aircraft] and (c.down == 430 or c.down == 431)) then
    return 'use gear up or gear down'
  end
  return ''
end
local function format_combos(c)
  if type(c.combos) ~= 'table' then return '' end
  local devices, out = {}, {}
  for dev, list in pairs(c.combos) do
    if type(dev) == 'string' and type(list) == 'table' then table.insert(devices, dev) end
  end
  table.sort(devices)
  for _, dev in ipairs(devices) do
    local dev_label = dev:gsub('%s*{[^}]*}', ''):gsub('^Radiomaster%s+', ''):gsub('(%S)%s+Joystick$', '%1')
    local prefix = (dev_label == '' or dev_label:lower() == 'keyboard') and '' or (dev_label .. ': ')
    for _, item in ipairs(c.combos[dev]) do
      if type(item) == 'table' and type(item.key) == 'string' and item.key ~= '' then
        local parts = {}
        if type(item.reformers) == 'table' then
          for _, r in ipairs(item.reformers) do
            if type(r) == 'string' and r ~= '' then table.insert(parts, r) end
          end
        end
        table.insert(parts, item.key)
        out[#out + 1] = field(prefix .. table.concat(parts, '+'))
      end
    end
  end
  return table.concat(out, '; ')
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
      f:write(field(c.hash),'\t',field(c.name),'\t',field(c.category),'\t',
        binding_reason(c, aircraft),'\t',format_combos(c),'\n')
    end
  end
  for _, c in ipairs(input.getProfileAxisCommands(profile)) do
    local reason = ''
    if c.cockpit_device_id ~= nil or not valid_action(c.action) or not c.action then
      reason = 'requires cockpit device axis adapter'
    end
    catalog['axis_' .. c.hash] = {axis=true,action=c.action,reason=reason}
    f:write('axis_',field(c.hash),'\t',field(c.name),'\t',field(c.category),
      '\t',reason,'\t',format_combos(c),'\n')
  end
  -- Documented global flight axes are available without a physical joystick.
  -- Read in the installed Scripts/Export.lua: values are -1..1, thrust is inverted.
  local flight_axes = {'Pitch','Roll','Rudder','Throttle Both','Throttle Left','Throttle Right'}
  for i, name in ipairs(flight_axes) do
    local action = 2000+i
    local hash = 'axis_a' .. action .. 'cdnil'
    if not catalog[hash] then
      catalog[hash] = {axis=true,action=action,reason=''}
      f:write(hash,'\t',name,'\tDocumented flight axis\t\t\n')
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
local function binding_hold_seconds(c, aircraft)
  local low = type(c.name) == 'string' and c.name:lower() or ''
  local modern = aircraft == 'FA-18C_hornet' or aircraft == 'F-16C_50'
    or aircraft == 'F-14B' or aircraft == 'F-14A-135-GR' or aircraft == 'F-14BU'
    or aircraft == 'F-22A'
  if modern and (low:find('gun trigger', 1, true) or low:find('second trigger detent', 1, true)
      or low:find('weapon release', 1, true)) then
    return 1.15
  end
  if low:find('target designator', 1, true) then
    return 0.35
  end
  return 0.2
end
local function release_busy(hash)
  for _, r in ipairs(releases) do
    if r.hash == hash then return true end
  end
  return false
end
local function send_binding(hash)
  local aircraft = binding_live()
  local catalogue = binding_catalogues[aircraft]
  local c = catalogue and catalogue[hash]
  if not c or c.axis or binding_reason(c, aircraft) ~= '' or release_busy(hash) then
    error('binding unavailable or busy')
  end
  local hold_s = binding_hold_seconds(c, aircraft)
  if c.cockpit_device_id ~= nil then
    -- Installed key commands can differ from clickable lever commands. Preserve
    -- the resolved device/action/value and use SetCommand, never a guessed axis.
    local device = Export.GetDevice and Export.GetDevice(c.cockpit_device_id)
    if not device or type(device.SetCommand) ~= 'function' then
      error('cockpit device input unavailable')
    end
    if c.up then releases[#releases + 1] = {device_id=c.cockpit_device_id,command=c.up,value=c.value_up,
      session=state.session,aircraft=aircraft,at=api.getRealTime()+hold_s,
      hash=hash,seq=state.request_seq} end
    device:SetCommand(c.down, c.value_down)
    state.last = 'bind ' .. hash .. (c.up and ' pending release' or ' sent')
    return
  end
  if c.down == 83 and not c.up then
    Export.LoSetCommand(83)
    eject_queue = {remaining=2, session=state.session, next_at=api.getRealTime()+0.12}
    state.last = 'bind ' .. hash .. ' sent (3x eject)'
    return
  end
  -- Register release BEFORE the press so an exception cannot leave it untracked.
  if c.up then releases[#releases + 1] = {command=c.up,value=c.value_up,session=state.session,
    aircraft=aircraft,at=api.getRealTime()+hold_s,hash=hash,seq=state.request_seq} end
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
  if #releases == 0 then return end
  local now = api.getRealTime()
  local data = Export and Export.LoGetSelfData and Export.LoGetSelfData()
  for idx = #releases, 1, -1 do
    local r = releases[idx]
    if now >= r.at then
      table.remove(releases, idx)
      if state.session ~= r.session or not data or data.Name ~= r.aircraft then
        if state.request_seq == r.seq then
          state.last = 'binding release abandoned: aircraft session changed'
        end
      else
        local ok
        if r.device_id then
          local dev = Export.GetDevice and Export.GetDevice(r.device_id)
          ok = dev and type(dev.SetCommand) == 'function'
            and pcall(function() dev:SetCommand(r.command, r.value) end)
        else
          ok = pcall(Export.LoSetCommand, r.command, r.value)
        end
        if state.request_seq == r.seq then
          state.last = ok and ('bind ' .. r.hash .. ' sent and released') or 'binding release failed'
        end
      end
    end
  end
end

local function start_step(arg)
  local duration, list = arg:match('^([%d%.]+)_(.*)$')
  duration = tonumber(duration)
  local data = Export and Export.LoGetSelfData and Export.LoGetSelfData()
  if flight_step then error('previous step active; wait for automatic pause, do not retry') end
  if not finite(duration) or duration <= 0 or duration > 10
      or state.phase ~= 'simulation' or api.isMultiplayer() or not data
      or not Export.LoSetCommand or not Export.LoIsOwnshipExportAllowed
      or not Export.LoIsOwnshipExportAllowed() then error('flight step unavailable') end
  local catalogue, axes, seen, parts = binding_catalogues[data.Name] or {}, {}, {}, {}
  for item in list:gmatch('[^,]+') do
    local hash, value = item:match('^(axis_[%w_%.%-]+):(%-?[%d%.]+)$')
    value = tonumber(value)
    local c = hash and catalogue[hash]
    if not c or not c.axis or c.reason ~= '' or not finite(value) or math.abs(value) > 1
        or seen[hash] or #axes >= 4 then error('invalid flight step axis') end
    seen[hash] = true
    parts[#parts+1] = item
    axes[#axes+1] = {action=c.action,value=value}
  end
  if table.concat(parts, ',') ~= list then error('invalid flight step list') end
  -- This is one simultaneous control vector, never a flight procedure or feedback controller.
  flight_step = {until_time=api.getModelTime()+duration, session=state.session,
    aircraft=data.Name, seq=state.request_seq}
  api.setPause(false)
  for _, axis in ipairs(axes) do
    local ok = pcall(Export.LoSetCommand,axis.action,axis.value)
    if not ok then api.setPause(true); flight_step = nil; error('flight step send failed') end
  end
  state.last = 'step accepted'
end

local function finish_step()
  if not flight_step then return end
  local s = flight_step
  if s.session ~= state.session or s.aircraft ~= state.aircraft then flight_step = nil; return end
  if api.getModelTime() >= s.until_time then
    api.setPause(true)
    flight_step = nil
    if state.request_seq == s.seq then state.last = 'step completed' end
  end
end

-- Ownship flight observations from the installed Scripts/Export.lua contract.
-- No flight policy or action sequence lives in the hook. Missing APIs stay absent.
local function nearest_airfield(self_data)
  -- Same static terrain interfaces used by DCS MissionEditor AirdromeData/BeaconData.
  -- Cached per session for 5s so terrain scans never hitch DCS's main render thread.
  local now = api.getRealTime()
  if airfield_cache and airfield_cache.session == state.session and now < airfield_cache.expires then
    return airfield_cache.value
  end
  local terrain = require('terrain')
  local self = self_data or Export.LoGetSelfData()
  if not self or not self.Position then return nil end
  local nearest, distance, identifier
  for id, airfield in pairs(terrain.GetTerrainConfig('Airdromes') or {}) do
    local p = airfield.reference_point
    if p and finite(p.x) and finite(p.y) and not airfield.abandoned then
      local d = (p.x-self.Position.x)^2 + (p.y-self.Position.z)^2
      if not distance or d < distance then nearest, distance, identifier = airfield, d, id end
    end
  end
  local out = nearest and {id=identifier, name=nearest.names and nearest.names.en,
    reference_point=nearest.reference_point, distance_m=math.sqrt(distance),
    frequency=nearest.frequency,
    runways=terrain.getRunwayList(nearest.roadnet)} or nil
  airfield_cache = {session=state.session, expires=now + 5.0, value=out}
  return out
end

local function is_carrier_obj(obj)
  if type(obj) ~= 'table' then return false end
  local t = obj.Type
  if type(t) == 'table' then
    return t.level1 == 3 and t.level2 == 12 and (t.level3 == 12 or t.level3 == 13)
  end
  local nm = tostring(obj.Name or ''):lower()
  for _, pat in ipairs({'stennis', 'cvn', 'kuznecow', 'cv_1143', 'forrestal', 'tarawa', 'invincible', 'hermes'}) do
    if nm:find(pat, 1, true) then return true end
  end
  return false
end

local function nearest_carrier(self_data, world_objs)
  if not Export or not Export.LoGetSelfData or not Export.LoGetWorldObjects
      or not Export.LoIsObjectExportAllowed then return nil end
  local ok_allow, allowed = pcall(Export.LoIsObjectExportAllowed)
  if not ok_allow or not allowed then return nil end
  local self = self_data or Export.LoGetSelfData()
  if not self or type(self.Position) ~= 'table'
      or not finite(self.Position.x) or not finite(self.Position.y)
      or not finite(self.Position.z) then return nil end
  local objs = world_objs
  if objs == nil then
    local ok_wo, res = pcall(Export.LoGetWorldObjects)
    if not ok_wo or type(res) ~= 'table' then return nil end
    objs = res
  end
  local player_id = nil
  if type(Export.LoGetPlayerPlaneId) == 'function' then
    local ok_pid, pid = pcall(Export.LoGetPlayerPlaneId)
    if ok_pid then player_id = pid end
  end
  local best, best_id, best_d2 = nil, nil, 3704 * 3704
  for id, obj in pairs(objs) do
    if (player_id == nil or id ~= player_id) and is_carrier_obj(obj)
        and type(obj.Position) == 'table'
        and finite(obj.Position.x) and finite(obj.Position.z) then
      local same_side = false
      if self.CoalitionID ~= nil and obj.CoalitionID ~= nil then
        same_side = (obj.CoalitionID == self.CoalitionID)
      elseif type(self.Coalition) == 'string' and type(obj.Coalition) == 'string'
          and self.Coalition ~= '' and obj.Coalition ~= '' then
        same_side = (obj.Coalition == self.Coalition)
      end
      if same_side then
        local dx = self.Position.x - obj.Position.x
        local dz = self.Position.z - obj.Position.z
        local d2 = dx * dx + dz * dz
        if d2 <= best_d2 then
          best, best_id, best_d2 = obj, id, d2
        end
      end
    end
  end
  if not best then return nil end
  local dx = self.Position.x - best.Position.x
  local dz = self.Position.z - best.Position.z
  local dy = self.Position.y - (finite(best.Position.y) and best.Position.y or 0)
  local hdg = finite(best.Heading) and best.Heading or 0
  local c, s = math.cos(hdg), math.sin(hdg)
  local spd = finite(best.Speed) and best.Speed or nil
  local mt = api.getModelTime()
  if not spd and finite(mt) then
    if carrier_track and carrier_track.session == state.session and carrier_track.id == best_id then
      local dt = mt - carrier_track.t
      if dt >= 0.25 and dt <= 10.0 then
        local vx = (best.Position.x - carrier_track.x) / dt
        local vz = (best.Position.z - carrier_track.z) / dt
        spd = math.sqrt(vx * vx + vz * vz)
        carrier_track = {session=state.session, id=best_id, x=best.Position.x, z=best.Position.z, t=mt, speed=spd}
      elseif dt < 0 or dt > 10.0 then
        carrier_track = {session=state.session, id=best_id, x=best.Position.x, z=best.Position.z, t=mt, speed=nil}
      else
        spd = carrier_track.speed
      end
    else
      carrier_track = {session=state.session, id=best_id, x=best.Position.x, z=best.Position.z, t=mt, speed=nil}
    end
  end
  local label = (type(best.UnitName) == 'string' and best.UnitName ~= '')
    and best.UnitName or tostring(best.Name or 'Carrier')
  local out = {
    name = clean(label):sub(1, 64),
    type = clean(tostring(best.Name or '')):sub(1, 64),
    distance_m = math.floor(math.sqrt(best_d2) * 10 + 0.5) / 10,
    rel_fwd_m = math.floor((dx * c + dz * s) * 10 + 0.5) / 10,
    rel_right_m = math.floor((-dx * s + dz * c) * 10 + 0.5) / 10,
    rel_alt_m = math.floor(dy * 10 + 0.5) / 10,
    heading_deg = math.floor((((hdg * 57.2957795) % 360) * 10) + 0.5) / 10,
  }
  if finite(spd) then out.speed_mps = math.floor(spd * 100 + 0.5) / 100 end
  return out
end

local function incoming_missile(self_data, world_objs)
  if state.phase ~= 'simulation' or api.isMultiplayer() or not Export
      or not Export.LoGetWorldObjects or not Export.LoGetSelfData then return nil end
  if type(Export.LoIsObjectExportAllowed) == 'function' then
    local oka, allowed = pcall(Export.LoIsObjectExportAllowed)
    if not oka or not allowed then return nil end
  end
  local me = self_data
  if me == nil then
    local oks, res = pcall(Export.LoGetSelfData)
    if not oks then return nil end
    me = res
  end
  if type(me) ~= 'table' or type(me.Position) ~= 'table' then return nil end
  local sx, sy, sz = me.Position.x, me.Position.y, me.Position.z
  local hdg = finite(me.Heading) and me.Heading or 0
  if not (finite(sx) and finite(sy) and finite(sz)) then return nil end
  local objs = world_objs
  if objs == nil then
    local oko, res = pcall(Export.LoGetWorldObjects)
    if not oko or type(res) ~= 'table' then return nil end
    objs = res
  end
  if missile_tracks.session ~= state.session then missile_tracks = {session=state.session, seen={}} end
  local prev_seen, next_seen, mt = missile_tracks.seen, {}, api.getModelTime()
  local count, best_dist, best_az, best_name = 0, math.huge, nil, ''
  for id, obj in pairs(objs) do
    if type(obj) == 'table' and type(obj.Type) == 'table'
        and obj.Type.level1 == 4 and obj.Type.level2 == 4
        and type(obj.Position) == 'table'
        and finite(obj.Position.x) and finite(obj.Position.y) and finite(obj.Position.z) then
      local same_side = me.CoalitionID ~= nil and obj.CoalitionID ~= nil and obj.CoalitionID == me.CoalitionID
      if not same_side then
        local dx = obj.Position.x - sx
        local dy = obj.Position.y - sy
        local dz = obj.Position.z - sz
        local dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist <= 35000 then
          local key = tostring(id)
          next_seen[key] = {d=dist, t=mt}
          local prev = prev_seen[key]
          local dt = (prev ~= nil and finite(mt)) and (mt - prev.t) or 0
          local closing = prev ~= nil and dt > 0.05 and ((prev.d - dist) / dt) >= 60.0
          if closing then
            count = count + 1
            if dist < best_dist then
              best_dist = dist
              local abs_az = math.atan2(dz, dx)
              best_az = ((abs_az - hdg) * 57.2957795) % 360
              best_name = clean(tostring(obj.Name or 'missile')):sub(1, 32)
            end
          end
        end
      end
    end
  end
  missile_tracks.seen = next_seen
  if count == 0 then return nil end
  return {
    count = count,
    bearing_deg = best_az,
    range_nm = math.floor((best_dist / 1852.0) * 10 + 0.5) / 10,
    name = best_name,
  }
end

local _SHOT_SNIPPET = [[
  if not world or not world.event then return "" end
  _G._dcsctl_events = _G._dcsctl_events or {}
  if not _G._dcsctl_ev_installed and world.addEventHandler then
    _G._dcsctl_ev_installed = true
    world.addEventHandler({onEvent=function(self, e)
      if not e or not world.event then return end
      local id = e.id
      if id == world.event.S_EVENT_SHOT or id == world.event.S_EVENT_HIT or id == world.event.S_EVENT_DEAD then
        local ev = _G._dcsctl_events
        local ok1, init = pcall(function()
          return e.initiator and e.initiator.getName and e.initiator:getName() or ""
        end)
        local ok2, tgt = pcall(function()
          local t = e.target or (e.weapon and e.weapon.getTarget and e.weapon:getTarget())
          return t and t.getName and t:getName() or ""
        end)
        local ok3, wpn = pcall(function()
          return e.weapon and e.weapon.getTypeName and e.weapon:getTypeName() or ""
        end)
        local function sc(v) return tostring(v or ""):gsub("[\t\r\n]+", " ") end
        ev[#ev+1] = string.format("%d\t%.1f\t%s\t%s\t%s", id, e.time or 0,
          sc(ok1 and init or ""), sc(ok2 and tgt or ""), sc(ok3 and wpn or ""))
        if #ev > 50 then table.remove(ev, 1) end
      end
    end})
  end
  local okpl, pl = pcall(function() return world.getPlayer and world.getPlayer() end)
  local pname = (okpl and pl and pl.getName and pl:getName()) or ""
  if pname == "" then return "" end
  local nowt = timer and timer.getTime and timer.getTime() or 0
  local hit_t = {}
  local evs = _G._dcsctl_events
  for i = #evs, 1, -1 do
    local eid, ts, init, tgt, wpn = evs[i]:match("^(%d+)\t([^\t]+)\t([^\t]*)\t([^\t]*)\t(.*)$")
    local n_id, n_t = tonumber(eid), tonumber(ts)
    if n_id and n_t and tgt == pname and init ~= "" and init ~= pname then
      if n_id == 2 or n_id == 8 then
        if not hit_t[init] or n_t > hit_t[init] then hit_t[init] = n_t end
      elseif n_id == 1 then
        local age = nowt - n_t
        if age >= -1.0 and age <= 12.0 and (not hit_t[init] or hit_t[init] < n_t) then
          local brg = ""
          pcall(function()
            local u = Unit.getByName(init)
            if u and u:isExist() and pl:isExist() then
              local up, pp = u:getPoint(), pl:getPoint()
              brg = string.format("%.1f", (math.atan2(up.z - pp.z, up.x - pp.x) * 57.2957795) % 360)
            end
          end)
          return string.format("%.1f\t%s\t%s\t%s", math.max(0, age), init, wpn, brg)
        end
      end
    end
  end
  return ""
]]

local function latest_player_shot()
  if state.phase ~= 'simulation' or api.isMultiplayer() or api.getPause()
      or not net or not net.dostring_in then return nil end
  local ok, out = pcall(net.dostring_in, 'mission', _SHOT_SNIPPET)
  if not ok or type(out) ~= 'string' or out == '' then return nil end
  local age, shooter, wpn, brg = out:match('^([^\t]+)\t([^\t]*)\t([^\t]*)\t(.*)$')
  if not age then return nil end
  return {age = tonumber(age) or 0, shooter = clean(shooter):sub(1, 32), weapon = clean(wpn):sub(1, 32),
    bearing_deg = tonumber(brg)}
end

local function valid_vec3(v)
  return type(v) == 'table' and finite(v.x) and finite(v.y) and finite(v.z)
end

local function read_camera_pose()
  if not Export or type(Export.LoGetCameraPosition) ~= 'function' then return nil end
  local ok, cam = pcall(Export.LoGetCameraPosition)
  if not ok or type(cam) ~= 'table' then return nil end
  if not (valid_vec3(cam.p) and valid_vec3(cam.x) and valid_vec3(cam.y) and valid_vec3(cam.z)) then
    return nil
  end
  return cam
end

local function resolve_camera_udp_port()
  local raw = _G and _G.dcsctl_camera_udp_port
  if raw == nil and os and type(os.getenv) == 'function' then
    local ok, env_v = pcall(os.getenv, 'DCSCTL_CAMERA_UDP_PORT')
    if ok then raw = env_v end
  end
  local port = tonumber(raw)
  if finite(port) and port >= 1 and port <= 65535 and port == math.floor(port) then
    return port
  end
  return 17960
end

local function get_cam_udp()
  if cam_udp_sock ~= nil then return cam_udp_sock end
  if cam_udp_init_tried then return nil end
  cam_udp_init_tried = true
  if lfs and type(lfs.currentdir) == 'function' then
    local okd, cur = pcall(lfs.currentdir)
    if okd and type(cur) == 'string' and cur ~= '' then
      local lua_p = cur .. '/LuaSocket/?.lua'
      local dll_p = cur .. '/LuaSocket/?.dll'
      if type(package.path) == 'string' and not package.path:find('LuaSocket', 1, true) then
        package.path = package.path .. ';' .. lua_p
      end
      if type(package.cpath) == 'string' and not package.cpath:find('LuaSocket', 1, true) then
        package.cpath = package.cpath .. ';' .. dll_p
      end
    end
  end
  local ok, sockmod = pcall(require, 'socket')
  if not ok or type(sockmod) ~= 'table' or type(sockmod.udp) ~= 'function' then return nil end
  local oku, udp = pcall(sockmod.udp)
  if not oku or not udp then return nil end
  pcall(function() if type(udp.settimeout) == 'function' then udp:settimeout(0) end end)
  cam_udp_sock = udp
  return cam_udp_sock
end

local function read_camera_fov()
  if cam_fov_failed or not Export or type(Export.LoCreateCameraRequest) ~= 'function' then
    return nil
  end
  local ok, req = pcall(Export.LoCreateCameraRequest)
  if not ok then
    cam_fov_failed = true
    return nil
  end
  if type(req) == 'table' and finite(req.fov) and req.fov > 0 and req.fov < 180 then
    return req.fov
  end
  return nil
end

local function emit_camera_udp(now)
  if state.phase ~= 'simulation' or not Export
      or type(Export.LoGetCameraPosition) ~= 'function'
      or type(Export.LoIsOwnshipExportAllowed) ~= 'function' then
    return
  end
  local oka, permitted = pcall(Export.LoIsOwnshipExportAllowed)
  if not oka or not permitted then return end
  local udp = get_cam_udp()
  if not udp or type(udp.sendto) ~= 'function' then return end
  local cam = read_camera_pose()
  if not cam then return end
  local sx, sy, sz, hdg, pitch, bank = nil, nil, nil, nil, nil, nil
  if type(Export.LoGetSelfData) == 'function' then
    local oks, sd = pcall(Export.LoGetSelfData)
    if oks and type(sd) == 'table' then
      if type(sd.Position) == 'table' then
        sx, sy, sz = sd.Position.x, sd.Position.y, sd.Position.z
      end
      hdg, pitch, bank = sd.Heading, sd.Pitch, sd.Bank
    end
  end
  local fov = read_camera_fov()
  local is_paused = false
  if api and type(api.getPause) == 'function' then
    local okp, pv = pcall(api.getPause)
    if okp and pv then is_paused = true end
  end
  local menu_or_pause = menu_open or is_paused
  local payload = string.format(
    '{"px":%s,"py":%s,"pz":%s,"xx":%s,"xy":%s,"xz":%s,"yx":%s,"yy":%s,"yz":%s,'
      .. '"zx":%s,"zy":%s,"zz":%s,"sx":%s,"sy":%s,"sz":%s,"hdg":%s,"pitch":%s,'
      .. '"bank":%s,"phase":"%s","menu":%s,"fov":%s,"t":%.3f}',
    json_num(cam.p.x, '%.3f'), json_num(cam.p.y, '%.3f'), json_num(cam.p.z, '%.3f'),
    json_num(cam.x.x, '%.5f'), json_num(cam.x.y, '%.5f'), json_num(cam.x.z, '%.5f'),
    json_num(cam.y.x, '%.5f'), json_num(cam.y.y, '%.5f'), json_num(cam.y.z, '%.5f'),
    json_num(cam.z.x, '%.5f'), json_num(cam.z.y, '%.5f'), json_num(cam.z.z, '%.5f'),
    json_num(sx, '%.3f'), json_num(sy, '%.3f'), json_num(sz, '%.3f'),
    json_num(hdg, '%.5f'), json_num(pitch, '%.5f'), json_num(bank, '%.5f'),
    json_str(state.phase), menu_or_pause and 'true' or 'false',
    json_num(fov, '%.2f'), finite(now) and now or 0
  )
  if #payload <= 512 then
    pcall(udp.sendto, udp, payload, '127.0.0.1', resolve_camera_udp_port())
  end
end

local function world_obj_category(obj)
  local t = type(obj.Type) == 'table' and obj.Type or nil
  if not t then return 'ground' end
  if t.level1 == 4 then return nil end
  if t.level1 == 1 then return 'air' end
  if t.level1 == 3 then return 'ship' end
  if t.level1 == 2 or t.level1 == 5 then return 'ground' end
  return 'ground'
end

local function world_obj_coalition(obj, own_coalition_id)
  local cid = obj.CoalitionID
  if own_coalition_id == 1 or own_coalition_id == 2 then
    if cid == own_coalition_id then return 'friendly' end
    if cid == 1 or cid == 2 then return 'hostile' end
    if cid == 0 then return 'neutral' end
  end
  if type(obj.Coalition) == 'string' and obj.Coalition ~= '' then
    local low = clean_pipe(obj.Coalition):lower()
    if low == 'enemies' or low == 'hostile' then return 'hostile' end
    if low == 'allies' or low == 'friendly' then return 'friendly' end
    if low == 'neutral' then return 'neutral' end
    return clean_pipe(obj.Coalition):sub(1, 16)
  end
  if cid == 1 then return 'red' end
  if cid == 2 then return 'blue' end
  if cid == 0 then return 'neutral' end
  return 'unknown'
end

local function track_gaze_kinematics(id, obj, cam_p)
  local spd_kt = finite(obj.Speed) and math.floor(obj.Speed * 1.9438445 + 0.5) or 0
  local aspect = ''
  local mt = api.getModelTime()
  if finite(mt) and id ~= nil and type(obj.Position) == 'table' then
    local prev = gaze_tracks[id]
    if prev and prev.session == state.session then
      local dt = mt - prev.t
      if dt >= 0.35 and dt <= 8.0 then
        local vx = (obj.Position.x - prev.x) / dt
        local vz = (obj.Position.z - prev.z) / dt
        local spd_mps = math.sqrt(vx * vx + vz * vz)
        if spd_kt == 0 then spd_kt = math.floor(spd_mps * 1.9438445 + 0.5) end
        if spd_mps >= 15.0 then
          local tox, toz = cam_p.x - obj.Position.x, cam_p.z - obj.Position.z
          local to_len = math.sqrt(tox * tox + toz * toz)
          if to_len >= 10.0 then
            local c = (vx * tox + vz * toz) / (spd_mps * to_len)
            if c >= 0.70 then aspect = 'HOT'
            elseif c >= 0.25 then aspect = 'FLANK'
            elseif c >= -0.35 then aspect = 'BEAM'
            else aspect = 'DRAGGING' end
          end
        end
        gaze_tracks[id] = {
          session=state.session, x=obj.Position.x, z=obj.Position.z, t=mt,
          spd_kt=spd_kt, aspect=aspect,
        }
      elseif dt < 0 or dt > 8.0 then
        gaze_tracks[id] = {
          session=state.session, x=obj.Position.x, z=obj.Position.z, t=mt,
          spd_kt=spd_kt, aspect='',
        }
      else
        if spd_kt == 0 and finite(prev.spd_kt) then spd_kt = prev.spd_kt end
        aspect = prev.aspect or ''
      end
    else
      gaze_tracks[id] = {
        session=state.session, x=obj.Position.x, z=obj.Position.z, t=mt,
        spd_kt=spd_kt, aspect='',
      }
    end
  end
  return spd_kt, aspect
end

local function collect_world_gaze(cam, world_objs, own_coalition_id)
  local fx, fy, fz = cam.x.x, cam.x.y, cam.x.z
  local flen = math.sqrt(fx * fx + fy * fy + fz * fz)
  if not finite(flen) or flen < 1e-6 then return {}, {} end
  fx, fy, fz = fx / flen, fy / flen, fz / flen
  local cos_limit = 0.951056516
  local player_id = nil
  if Export and type(Export.LoGetPlayerPlaneId) == 'function' then
    local okp, pid = pcall(Export.LoGetPlayerPlaneId)
    if okp then player_id = pid end
  end
  local hits = {}
  local hostile_hits = {}
  if type(world_objs) == 'table' then
    for id, obj in pairs(world_objs) do
      if (player_id == nil or id ~= player_id) and type(obj) == 'table'
          and valid_vec3(obj.Position) then
        local cat = world_obj_category(obj)
        if cat ~= nil then
          local dx = obj.Position.x - cam.p.x
          local dy = obj.Position.y - cam.p.y
          local dz = obj.Position.z - cam.p.z
          local dist = math.sqrt(dx * dx + dy * dy + dz * dz)
          if dist >= 5.0 and dist <= 150000.0 then
            local dot = (dx * fx + dy * fy + dz * fz) / dist
            if dot >= cos_limit then
              if dot > 1.0 then dot = 1.0 end
              local look_deg = math.acos(dot) * 57.2957795
              if look_deg <= 18.0 then
                local nm = (type(obj.UnitName) == 'string' and obj.UnitName ~= '')
                  and obj.UnitName or tostring(obj.Name or 'Unknown')
                local utype = tostring(obj.Name or '')
                local spd_kt, aspect = track_gaze_kinematics(id, obj, cam.p)
                local coal = world_obj_coalition(obj, own_coalition_id)
                local rng_nm = dist / 1852.0
                local entry = {
                  name = clean_pipe(nm):sub(1, 36),
                  unit_type = clean_pipe(utype):sub(1, 28),
                  category = cat,
                  coalition = coal,
                  range_nm = rng_nm,
                  look_deg = look_deg,
                  alt_ft = math.floor(obj.Position.y * 3.2808399 + 0.5),
                  speed_kt = spd_kt,
                  aspect = aspect,
                  obj_id = tostring(id or ''),
                  gaze_score = 1.0 / ((1.0 + look_deg / 3.0) * (1.0 + rng_nm / 15.0)),
                }
                hits[#hits + 1] = entry
                if cat == 'air' and coal == 'hostile' then
                  hostile_hits[#hostile_hits + 1] = entry
                end
              end
            end
          end
        end
      end
    end
  end
  local okt, terrain = pcall(require, 'terrain')
  if okt and type(terrain) == 'table' and type(terrain.GetTerrainConfig) == 'function' then
    local oka, airdromes = pcall(terrain.GetTerrainConfig, 'Airdromes')
    if oka and type(airdromes) == 'table' then
      for _, af in pairs(airdromes) do
        local p = type(af) == 'table' and af.reference_point or nil
        if p and finite(p.x) and finite(p.y) and not af.abandoned then
          local ay = 0.0
          if type(terrain.GetHeight) == 'function' then
            local okh, h = pcall(terrain.GetHeight, p.x, p.y)
            if okh and finite(h) then ay = h end
          end
          local dx = p.x - cam.p.x
          local dy = ay - cam.p.y
          local dz = p.y - cam.p.z
          local dist = math.sqrt(dx * dx + dy * dy + dz * dz)
          if dist >= 50.0 and dist <= 111120.0 then
            local dot = (dx * fx + dy * fy + dz * fz) / dist
            if dot >= cos_limit then
              if dot > 1.0 then dot = 1.0 end
              local look_deg = math.acos(dot) * 57.2957795
              if look_deg <= 18.0 then
                local aname = (type(af.names) == 'table' and af.names.en)
                  or tostring(af.id or 'Airfield')
                hits[#hits + 1] = {
                  name = clean_pipe(aname):sub(1, 36),
                  unit_type = 'Airdrome',
                  category = 'airfield',
                  coalition = 'neutral',
                  range_nm = dist / 1852.0,
                  look_deg = look_deg,
                  alt_ft = math.floor(ay * 3.2808399 + 0.5),
                  speed_kt = 0,
                }
              end
            end
          end
        end
      end
    end
  end
  table.sort(hits, function(a, b)
    if math.abs(a.look_deg - b.look_deg) > 1e-4 then return a.look_deg < b.look_deg end
    return a.range_nm < b.range_nm
  end)
  table.sort(hostile_hits, function(a, b)
    if math.abs(a.gaze_score - b.gaze_score) > 1e-6 then return a.gaze_score > b.gaze_score end
    if math.abs(a.look_deg - b.look_deg) > 1e-4 then return a.look_deg < b.look_deg end
    return a.range_nm < b.range_nm
  end)
  local out = {}
  for i = 1, math.min(3, #hits) do out[i] = hits[i] end
  local hout = {}
  for i = 1, math.min(5, #hostile_hits) do hout[i] = hostile_hits[i] end
  return out, hout
end

local function scan_cockpit_radios()
  local now = api.getRealTime()
  if radio_scan_cache and radio_scan_cache.session == state.session
      and now < radio_scan_cache.expires then
    return radio_scan_cache.value
  end
  local radios = {}
  if Export and type(Export.GetDevice) == 'function' then
    for id = 1, 120 do
      local okd, dev = pcall(Export.GetDevice, id)
      if okd and dev ~= nil then
        local okf, has_freq = pcall(function() return type(dev.get_frequency) == 'function' end)
        local oko, has_on = pcall(function() return type(dev.is_on) == 'function' end)
        if okf and has_freq and oko and has_on then
          local ok1, freq_raw = pcall(function() return dev:get_frequency() end)
          local ok2, on_raw = pcall(function() return dev:is_on() end)
          if ok1 and finite(freq_raw) and freq_raw >= 0 then
            local mod_str = 'AM'
            local okm, mod_val = pcall(function()
              if type(dev.get_modulation) == 'function' then return dev:get_modulation() end
              return nil
            end)
            if okm and mod_val ~= nil then
              if mod_val == 1 or tostring(mod_val):upper() == 'FM' then
                mod_str = 'FM'
              elseif mod_val == 0 or tostring(mod_val):upper() == 'AM' then
                mod_str = 'AM'
              else
                mod_str = clean_pipe(tostring(mod_val)):sub(1, 8)
              end
            end
            local freq_mhz = freq_raw >= 10000 and (freq_raw / 1000000.0) or freq_raw
            radios[#radios + 1] = {
              dev_id = id,
              freq_mhz = freq_mhz,
              mod = mod_str,
              on = (ok2 and on_raw) and true or false,
            }
          end
        end
      end
    end
  end
  table.sort(radios, function(a, b)
    if a.on ~= b.on then return a.on end
    return a.dev_id < b.dev_id
  end)
  local top = {}
  for i = 1, math.min(4, #radios) do top[i] = radios[i] end
  radio_scan_cache = {session = state.session, expires = now + 1.0, value = top}
  return top
end

local function extract_freq_mhz(raw)
  if finite(raw) and raw > 0 then
    return raw >= 10000 and (raw / 1000000.0) or raw
  end
  if type(raw) == 'table' then
    for _, v in pairs(raw) do
      local f = extract_freq_mhz(v)
      if f and f >= 20.0 and f <= 500.0 then return f end
    end
  end
  return nil
end

local function find_group_tacan(grp)
  local pts = type(grp) == 'table' and type(grp.route) == 'table' and grp.route.points
  if type(pts) ~= 'table' then return '' end
  local function walk_tasks(tbl, depth)
    if type(tbl) ~= 'table' or depth > 6 then return '' end
    if tbl.id == 'ActivateBeacon' and type(tbl.params) == 'table' then
      local ch = tbl.params.channel
      if finite(ch) and ch >= 1 and ch <= 126 then
        local mode = tostring(tbl.params.modeChannel or 'X'):upper()
        if mode ~= 'Y' then mode = 'X' end
        return tostring(math.floor(ch)) .. mode
      end
    end
    for _, child in pairs(tbl) do
      if type(child) == 'table' then
        local found = walk_tasks(child, depth + 1)
        if found ~= '' then return found end
      end
    end
    return ''
  end
  for _, pt in pairs(pts) do
    local found = walk_tasks(pt.task, 0)
    if found ~= '' then return found end
  end
  return ''
end

local function scan_mission_stations(own_coalition_id, airfield)
  local mp = api and type(api.isMultiplayer) == 'function' and api.isMultiplayer()
  local valid_coal = (own_coalition_id == 1 or own_coalition_id == 2)
  local ckey = tostring(state.session) .. '|' .. tostring(own_coalition_id or 0)
  if not station_scan_cache or station_scan_cache.key ~= ckey then
    local easy_comms = nil
    local stations = {}
    local seen = {}
    local function add_station(name, role, freq_mhz, mod_str, tacan)
      if not finite(freq_mhz) or freq_mhz < 20.0 or freq_mhz > 500.0 then return end
      local lbl = clean_pipe(tostring(name or role)):sub(1, 32)
      local key = role .. '|' .. string.format('%.3f', freq_mhz) .. '|' .. lbl:lower()
      if seen[key] then return end
      seen[key] = true
      stations[#stations + 1] = {
        name = lbl,
        role = role,
        freq_mhz = freq_mhz,
        mod = (mod_str == 'FM') and 'FM' or 'AM',
        tacan = clean_pipe(tostring(tacan or '')):sub(1, 8),
      }
    end
    if api and type(api.getMissionOptions) == 'function' then
      local oko, opts = pcall(api.getMissionOptions)
      if oko and type(opts) == 'table' and type(opts.difficulty) == 'table'
          and type(opts.difficulty.easyCommunication) == 'boolean' then
        easy_comms = opts.difficulty.easyCommunication
      end
    end
    local mission = nil
    if not mp and api and type(api.getCurrentMission) == 'function' then
      local okm, cur = pcall(api.getCurrentMission)
      if okm and type(cur) == 'table' then
        mission = type(cur.mission) == 'table' and cur.mission or cur
      end
    end
    if type(mission) == 'table' then
      if type(mission.forcedOptions) == 'table'
          and type(mission.forcedOptions.easyCommunication) == 'boolean' then
        easy_comms = mission.forcedOptions.easyCommunication
      end
      local cname = valid_coal and ((own_coalition_id == 1) and 'red' or 'blue') or nil
      local ctbl = cname and type(mission.coalition) == 'table' and mission.coalition[cname] or nil
      if type(ctbl) == 'table' and type(ctbl.country) == 'table' then
        for _, country in pairs(ctbl.country) do
          if type(country) == 'table' then
            local ships = type(country.ship) == 'table' and country.ship.group or nil
            if type(ships) == 'table' then
              for _, grp in pairs(ships) do
                if type(grp) == 'table' and type(grp.units) == 'table' then
                  local tac = find_group_tacan(grp)
                  for _, u in pairs(grp.units) do
                    if type(u) == 'table' then
                      local ut = tostring(u.type or ''):lower()
                      local is_cv = ut:find('stennis', 1, true) or ut:find('cvn', 1, true)
                        or ut:find('kuznecow', 1, true) or ut:find('forrestal', 1, true)
                        or ut:find('tarawa', 1, true) or ut:find('invincible', 1, true)
                        or ut:find('hermes', 1, true) or ut:find('cv_1143', 1, true)
                      if is_cv then
                        local fm = extract_freq_mhz(u.frequency or grp.frequency)
                        local ms = (u.modulation == 1 or grp.modulation == 1) and 'FM' or 'AM'
                        add_station(u.name or u.type or 'Carrier', 'CARRIER', fm, ms, tac)
                      end
                    end
                  end
                end
              end
            end
            local planes = type(country.plane) == 'table' and country.plane.group or nil
            if type(planes) == 'table' then
              for _, grp in pairs(planes) do
                if type(grp) == 'table' then
                  local tsk = tostring(grp.task or '')
                  local role = (tsk == 'AWACS') and 'AWACS'
                    or ((tsk == 'Refueling') and 'TANKER' or nil)
                  if role then
                    local fm = extract_freq_mhz(grp.frequency)
                    local ms = (grp.modulation == 1) and 'FM' or 'AM'
                    local tac = (role == 'TANKER') and find_group_tacan(grp) or ''
                    local nm = grp.name
                    if type(grp.units) == 'table' and type(grp.units[1]) == 'table' then
                      local cs = grp.units[1].callsign
                      if type(cs) == 'table' and type(cs.name) == 'string' and cs.name ~= '' then
                        nm = cs.name
                      elseif type(grp.units[1].name) == 'string' and grp.units[1].name ~= '' then
                        nm = grp.units[1].name
                      end
                    end
                    add_station(nm or role, role, fm, ms, tac)
                  end
                end
              end
            end
          end
        end
      end
    end
    if valid_coal or mp then
      station_scan_cache = {key = ckey, session = state.session, easy_comms = easy_comms, stations = stations}
    else
      station_scan_cache = {key = '', session = state.session, easy_comms = easy_comms, stations = stations}
    end
  end
  local out = {}
  for _, st_item in ipairs(station_scan_cache.stations or {}) do
    if #out < 5 then out[#out + 1] = st_item end
  end
  if type(airfield) == 'table' and airfield.name then
    local af_freq = extract_freq_mhz(airfield.frequency)
    if af_freq and #out < 6 then
      out[#out + 1] = {
        name = clean_pipe(tostring(airfield.name)):sub(1, 32),
        role = 'AIRFIELD',
        freq_mhz = af_freq,
        mod = 'AM',
        tacan = '',
      }
    end
  end
  return station_scan_cache.easy_comms, out
end

local function write_radio_messages_file()
  local rf = io.open(radio_msg_path .. '.tmp', 'w')
  if not rf then return end
  rf:write('1\t', state.session, '\n')
  for _, m in ipairs(radio_messages) do
    rf:write(string.format('%.1f\t%s\t%s\n', m.t, m.src, m.text))
  end
  rf:close()
  local rm_r = os.remove(radio_msg_path)
  if rm_r or not (lfs and lfs.attributes and lfs.attributes(radio_msg_path, 'mode')) then
    os.rename(radio_msg_path .. '.tmp', radio_msg_path)
  end
end

local function record_radio_message(source, msg, subtitles)
  local body = (type(msg) == 'string' and msg ~= '') and msg
    or (type(subtitles) == 'string' and subtitles or nil)
  if type(body) ~= 'string' then return end
  local text = clean(body):gsub('\t', ' '):gsub('%s+', ' '):gsub('^%s+', ''):gsub('%s+$', '')
  if text == '' then return end
  text = text:sub(1, 220)
  local mt = api.getModelTime()
  local ts = finite(mt) and mt or 0.0
  radio_messages[#radio_messages + 1] = {t = ts, src = source, text = text}
  while #radio_messages > 8 do table.remove(radio_messages, 1) end
  write_radio_messages_file()
end

local function read_weather(self_data, airfield)
  local now = api.getRealTime()
  local out
  if weather_cache and weather_cache.session == state.session and now < weather_cache.expires then
    out = weather_cache.value
  else
    local w = {}
    if Export and type(Export.LoGetBasicAtmospherePressure) == 'function' then
      local okp, mmhg = pcall(Export.LoGetBasicAtmospherePressure)
      if okp and finite(mmhg) and mmhg > 400 and mmhg < 1000 then
        w.qnh_inhg = mmhg / 25.4
        w.qnh_hpa = mmhg * 1.33322387415
      end
    end
    if Export and type(Export.LoGetWindAtPoint) == 'function'
        and type(self_data) == 'table' and valid_vec3(self_data.Position) then
      local wx_p = self_data.Position
      if type(airfield) == 'table' and type(airfield.reference_point) == 'table'
          and finite(airfield.reference_point.x) and finite(airfield.reference_point.y) then
        local ay = 10.0
        local okt, terrain = pcall(require, 'terrain')
        if okt and type(terrain) == 'table' and type(terrain.GetHeight) == 'function' then
          local okh, h = pcall(terrain.GetHeight, airfield.reference_point.x, airfield.reference_point.y)
          if okh and finite(h) then ay = h + 10.0 end
        end
        wx_p = {x = airfield.reference_point.x, y = ay, z = airfield.reference_point.y}
      end
      local okw, r1, r2, r3 = pcall(Export.LoGetWindAtPoint, wx_p.x, wx_p.y, wx_p.z, false)
      local wx, wz = nil, nil
      if okw then
        if type(r1) == 'table' then
          wx, wz = r1.x, r1.z
        elseif finite(r1) and finite(r3) then
          wx, wz = r1, r3
        elseif finite(r1) and finite(r2) then
          wx, wz = r1, r2
        end
      end
      if finite(wx) and finite(wz) then
        local spd_mps = math.sqrt(wx * wx + wz * wz)
        if spd_mps < 0.05 then
          w.wind_dir_deg = 0.0
          w.wind_kt = 0.0
        else
          w.wind_dir_deg = (math.atan2(-wz, -wx) * 57.2957795) % 360
          w.wind_kt = spd_mps * 1.94384449
        end
      end
    end
    weather_cache = {session = state.session, expires = now + 1.0, value = w}
    out = w
  end
  local rwy_hdg, rwy_name = nil, nil
  if type(airfield) == 'table' and type(airfield.runways) == 'table' then
    local rw = airfield.runways[1]
    if type(rw) == 'table' then
      if finite(rw.edge1x) and finite(rw.edge1y) and finite(rw.edge2x) and finite(rw.edge2y) then
        rwy_hdg = (math.atan2(rw.edge2y - rw.edge1y, rw.edge2x - rw.edge1x) * 57.2957795) % 360
      elseif finite(rw.course) then
        rwy_hdg = (-rw.course * 57.2957795) % 360
      end
      if type(rw.edge1name) == 'string' and rw.edge1name ~= '' then
        rwy_name = clean(rw.edge1name):sub(1, 16)
      end
      if finite(rwy_hdg) and type(out) == 'table' and finite(out.wind_dir_deg)
          and finite(out.wind_kt) and out.wind_kt >= 1.0
          and type(rw.edge2name) == 'string' and rw.edge2name ~= '' then
        local diff = math.abs(((out.wind_dir_deg - rwy_hdg + 540.0) % 360.0) - 180.0)
        if diff > 90.0 then
          rwy_hdg = (rwy_hdg + 180.0) % 360.0
          rwy_name = clean(rw.edge2name):sub(1, 16)
        end
      end
    end
  end
  return out, rwy_hdg, rwy_name
end

local function write_flight(f)
  if state.phase ~= 'simulation' or not Export or not Export.LoIsOwnshipExportAllowed then return end
  local allowed, permitted = pcall(Export.LoIsOwnshipExportAllowed)
  if not allowed or not permitted then return end
  local count = 0
  local function flatten(prefix, value, depth)
    if count >= 400 or depth > 7 then return end
    if type(value) == 'table' then
      for key, child in pairs(value) do
        local name = tostring(key)
        if name:match('^[%w_]+$') then flatten(prefix .. '.' .. name, child, depth + 1) end
      end
    elseif finite(value) or type(value) == 'string' or type(value) == 'boolean' then
      f:write('flight.', prefix, '=', clean(tostring(value)):sub(1,160), '\n')
      count = count + 1
    end
  end
  local sources = {
    {'self', 'LoGetSelfData'}, {'ias_mps', 'LoGetIndicatedAirSpeed'},
    {'tas_mps', 'LoGetTrueAirSpeed'}, {'altitude_agl_m', 'LoGetAltitudeAboveGroundLevel'},
    {'altitude_msl_m', 'LoGetAltitudeAboveSeaLevel'}, {'vertical_speed_mps', 'LoGetVerticalVelocity'},
    {'mach', 'LoGetMachNumber'}, {'aoa_raw', 'LoGetAngleOfAttack'},
    {'sideslip_raw', 'LoGetAngleOfSideSlip'}, {'accel', 'LoGetAccelerationUnits'},
    {'velocity_mps', 'LoGetVectorVelocity'}, {'angular_velocity_radps', 'LoGetAngularVelocity'},
    {'mechanical', 'LoGetMechInfo'}, {'engine', 'LoGetEngineInfo'},
    {'navigation', 'LoGetNavigationInfo'},
  }
  flatten('step', {active=flight_step ~= nil,
    remaining_sim_seconds=flight_step and math.max(0,flight_step.until_time-api.getModelTime()) or 0}, 0)
  local self_data, agl_m = nil, nil
  local world_objs = nil
  if type(Export.LoGetWorldObjects) == 'function' and type(Export.LoIsObjectExportAllowed) == 'function' then
    local oka, allowed_obj = pcall(Export.LoIsObjectExportAllowed)
    if oka and allowed_obj then
      local okw, wo = pcall(Export.LoGetWorldObjects)
      if okw and type(wo) == 'table' then world_objs = wo end
    end
  end
  local cam = read_camera_pose()
  local self_src = sources[1]
  if type(Export[self_src[2]]) == 'function' then
    local oks, sd = pcall(Export[self_src[2]])
    if oks then
      if type(sd) == 'table' then self_data = sd end
      flatten(self_src[1], sd, 0)
    end
  end
  if count < 400 and type(self_data) == 'table' and finite(self_data.Heading)
      and type(Export.LoGetMagneticYaw) == 'function' then
    local okmy, myaw = pcall(Export.LoGetMagneticYaw)
    if okmy and finite(myaw) then
      local mv = (((self_data.Heading - myaw) * 57.2957795) + 540.0) % 360.0 - 180.0
      f:write('flight.self.mag_var_deg=', string.format('%.2f', mv), '\n')
      count = count + 1
    end
  end
  local own_coal = type(self_data) == 'table' and self_data.CoalitionID or nil
  if cam and count < 400 then
    local cam_fields = {
      {'px', string.format('%.3f', cam.p.x)}, {'py', string.format('%.3f', cam.p.y)},
      {'pz', string.format('%.3f', cam.p.z)},
      {'xx', string.format('%.6f', cam.x.x)}, {'xy', string.format('%.6f', cam.x.y)},
      {'xz', string.format('%.6f', cam.x.z)},
      {'yx', string.format('%.6f', cam.y.x)}, {'yy', string.format('%.6f', cam.y.y)},
      {'yz', string.format('%.6f', cam.y.z)},
      {'zx', string.format('%.6f', cam.z.x)}, {'zy', string.format('%.6f', cam.z.y)},
      {'zz', string.format('%.6f', cam.z.z)},
    }
    for _, cf in ipairs(cam_fields) do
      if count < 400 then
        f:write('flight.cam.', cf[1], '=', cf[2], '\n')
        count = count + 1
      end
    end
  end
  if count < 400 then
    f:write('flight.cam.menu_open=', tostring(menu_open), '\n')
    count = count + 1
  end
  if cam and count < 400 then
    local okg, gaze_hits, hostile_gaze = pcall(collect_world_gaze, cam, world_objs, own_coal)
    if okg and type(gaze_hits) == 'table' then
      for idx, g in ipairs(gaze_hits) do
        if count < 400 then
          f:write('flight.gaze.world.', idx, '=',
            string.format('%s|%s|%s|%s|%.1f|%.1f|%d|%d|%s|%s',
              g.name, g.unit_type, g.category, g.coalition,
              g.range_nm, g.look_deg, g.alt_ft, g.speed_kt,
              clean_pipe(g.aspect or ''), clean_pipe(g.obj_id or '')), '\n')
          count = count + 1
        end
      end
    end
    if okg and type(hostile_gaze) == 'table' then
      for idx, g in ipairs(hostile_gaze) do
        if count < 400 then
          f:write('flight.gaze.hostile.', idx, '=',
            string.format('%s|%s|%s|%s|%.1f|%.1f|%d|%d|%s|%s',
              g.name, g.unit_type, g.category, g.coalition,
              g.range_nm, g.look_deg, g.alt_ft, g.speed_kt,
              clean_pipe(g.aspect or ''), clean_pipe(g.obj_id or '')), '\n')
          count = count + 1
        end
      end
    end
  end
  for i = 2, #sources do
    local name, function_name = sources[i][1], sources[i][2]
    if type(Export[function_name]) == 'function' then
      local ok, value = pcall(Export[function_name])
      if ok then
        if name == 'altitude_agl_m' and finite(value) then agl_m = value end
        flatten(name, value, 0)
      end
    end
  end
  if count < 400 and Export then
    if type(Export.LoGetSightingSystemInfo) == 'function' then
      local oks, ssi = pcall(Export.LoGetSightingSystemInfo)
      if oks and type(ssi) == 'table' then
        if ssi.radar_on ~= nil and count < 400 then
          f:write('flight.radar.on=', tostring(ssi.radar_on), '\n'); count = count + 1
        end
        if type(ssi.PRF) == 'table' and ssi.PRF.current and count < 400 then
          f:write('flight.radar.prf=', clean(ssi.PRF.current), '\n'); count = count + 1
        end
        if finite(ssi.scale) and count < 400 then
          f:write('flight.radar.scale_m=', string.format('%.0f', ssi.scale), '\n'); count = count + 1
        end
        if type(ssi.ScanZone) == 'table' then
          if finite(ssi.ScanZone.azimuth) and count < 400 then
            local az_deg = string.format('%.1f', ssi.ScanZone.azimuth * 57.2957795)
            f:write('flight.radar.scan_az_deg=', az_deg, '\n'); count = count + 1
          end
          if finite(ssi.ScanZone.elevation) and count < 400 then
            local el_deg = string.format('%.1f', ssi.ScanZone.elevation * 57.2957795)
            f:write('flight.radar.scan_elev_deg=', el_deg, '\n'); count = count + 1
          end
        end
        if type(ssi.TDC) == 'table' and finite(ssi.TDC.x) and finite(ssi.TDC.y) and count < 400 then
          f:write('flight.radar.tdc=', string.format('%.3f,%.3f', ssi.TDC.x, ssi.TDC.y), '\n'); count = count + 1
        end
        if ssi.LaunchAuthorized ~= nil and count < 400 then
          f:write('flight.radar.launch_auth=', tostring(ssi.LaunchAuthorized), '\n'); count = count + 1
        end
      end
    end
    if type(Export.LoGetLockedTargetInformation) == 'function' then
      local okl, locked = pcall(Export.LoGetLockedTargetInformation)
      if okl and type(locked) == 'table' then
        local lc = 0
        for _, t in ipairs(locked) do
          if type(t) == 'table' then
            lc = lc + 1
            if lc <= 4 and count < 400 then
              local dist_nm = finite(t.distance) and (t.distance / 1852.0) or 0.0
              local fim = finite(t.fim) and (t.fim * 57.2957795) or 0.0
              local fin = finite(t.fin) and (t.fin * 57.2957795) or 0.0
              local spd = 0
              if type(t.velocity) == 'table' and finite(t.velocity.x) and finite(t.velocity.z) then
                spd = math.floor(math.sqrt(t.velocity.x * t.velocity.x + t.velocity.z * t.velocity.z) * 1.9438445 + 0.5)
              end
              local fl = type(t.flags) == 'number' and tostring(t.flags) or ''
              f:write('flight.radar.locked.', lc, '=',
                string.format('%s|%.1f|%.1f|%.1f|%d|%s',
                  clean_pipe(tostring(t.ID or '')), dist_nm, fim, fin, spd, fl), '\n')
              count = count + 1
            end
          end
        end
        if count < 400 then
          f:write('flight.radar.locked_count=', lc, '\n'); count = count + 1
        end
      end
    end
    if type(Export.LoGetTargetInformation) == 'function' then
      local okt, trks = pcall(Export.LoGetTargetInformation)
      if okt and type(trks) == 'table' and count < 400 then
        local tc = 0
        for _, t in ipairs(trks) do
          if type(t) == 'table' then
            tc = tc + 1
            if tc <= 6 and count < 400 then
              local dist_nm = finite(t.distance) and (t.distance / 1852.0) or 0.0
              local fim = finite(t.fim) and (t.fim * 57.2957795) or 0.0
              local fin = finite(t.fin) and (t.fin * 57.2957795) or 0.0
              local spd = 0
              if type(t.velocity) == 'table' and finite(t.velocity.x) and finite(t.velocity.z) then
                spd = math.floor(math.sqrt(t.velocity.x * t.velocity.x + t.velocity.z * t.velocity.z) * 1.9438445 + 0.5)
              end
              local fl = type(t.flags) == 'number' and tostring(t.flags) or ''
              f:write('flight.radar.tracks.', tc, '=',
                string.format('%s|%.1f|%.1f|%.1f|%d|%s',
                  clean_pipe(tostring(t.ID or '')), dist_nm, fim, fin, spd, fl), '\n')
              count = count + 1
            end
          end
        end
        if count < 400 then
          f:write('flight.radar.track_count=', tc, '\n'); count = count + 1
        end
      end
    end
  end
  if count < 400 then
    local okrad, radios = pcall(scan_cockpit_radios)
    if okrad and type(radios) == 'table' then
      for idx, r in ipairs(radios) do
        if count < 400 then
          f:write('flight.radios.', idx, '=',
            string.format('%d|%.3f|%s|%s', r.dev_id, r.freq_mhz, r.mod, tostring(r.on)), '\n')
          count = count + 1
        end
      end
    end
  end
  if #radio_messages > 0 and count < 400 then
    local emitted = 0
    for idx = #radio_messages, 1, -1 do
      if emitted >= 3 or count >= 400 then break end
      local m = radio_messages[idx]
      emitted = emitted + 1
      f:write('flight.radio_msg.', emitted, '=',
        string.format('%.1f|%s|%s', m.t, m.src, clean_pipe(m.text):sub(1, 140)), '\n')
      count = count + 1
    end
  end
  local ok_af, airfield = pcall(nearest_airfield, self_data)
  local af_val = ok_af and airfield or nil
  if count < 400 then
    local okst, easy_c, stations = pcall(scan_mission_stations, own_coal, af_val)
    if okst then
      if type(easy_c) == 'boolean' and count < 400 then
        f:write('flight.radios.easy_comms=', tostring(easy_c), '\n')
        count = count + 1
      end
      if type(stations) == 'table' then
        for idx, s in ipairs(stations) do
          if count < 400 then
            f:write('flight.stations.', idx, '=',
              string.format('%s|%s|%.3f|%s|%s', s.name, s.role, s.freq_mhz, s.mod, s.tacan), '\n')
            count = count + 1
          end
        end
      end
    end
  end
  if count < 400 then
    local okwx, wx, rwy_hdg, rwy_name = pcall(read_weather, self_data, af_val)
    if okwx and type(wx) == 'table' then
      if finite(wx.qnh_inhg) and count < 400 then
        f:write('flight.weather.qnh_inhg=', string.format('%.2f', wx.qnh_inhg), '\n')
        count = count + 1
      end
      if finite(wx.qnh_hpa) and count < 400 then
        f:write('flight.weather.qnh_hpa=', string.format('%.1f', wx.qnh_hpa), '\n')
        count = count + 1
      end
      if finite(wx.wind_dir_deg) and count < 400 then
        f:write('flight.weather.wind_dir_deg=', string.format('%.0f', wx.wind_dir_deg), '\n')
        count = count + 1
      end
      if finite(wx.wind_kt) and count < 400 then
        f:write('flight.weather.wind_kt=', string.format('%.1f', wx.wind_kt), '\n')
        count = count + 1
      end
      if finite(rwy_hdg) and count < 400 then
        f:write('flight.weather.runway_hdg_deg=', string.format('%.0f', rwy_hdg), '\n')
        count = count + 1
      end
      if type(rwy_name) == 'string' and rwy_name ~= '' and count < 400 then
        f:write('flight.weather.runway_name=', rwy_name, '\n')
        count = count + 1
      end
    end
  end
  if agl_m == nil or agl_m <= 3000 then
    local okc, carrier = pcall(nearest_carrier, self_data, world_objs)
    if okc and type(carrier) == 'table' then
      local ckeys = {'name', 'type', 'distance_m', 'rel_fwd_m', 'rel_right_m', 'rel_alt_m', 'heading_deg', 'speed_mps'}
      for _, ck in ipairs(ckeys) do
        if carrier[ck] ~= nil then
          f:write('flight.carrier.', ck, '=', clean(tostring(carrier[ck])):sub(1, 64), '\n')
          count = count + 1
        end
      end
    end
  end
  if ok_af then flatten('nearest_airfield', airfield, 0) end
  if type(Export.LoGetSnares) == 'function' then
    local oks, sn = pcall(Export.LoGetSnares)
    if oks and type(sn) == 'table' then
      if finite(sn.chaff) then f:write('flight.snares.chaff=', math.floor(sn.chaff), '\n'); count = count + 1 end
      if finite(sn.flare) then f:write('flight.snares.flare=', math.floor(sn.flare), '\n'); count = count + 1 end
    end
  end
  if type(Export.LoGetPayloadInfo) == 'function' then
    local okp, pl = pcall(Export.LoGetPayloadInfo)
    if okp and type(pl) == 'table' then
      local shells = type(pl.Cannon) == 'table' and finite(pl.Cannon.shells) and math.floor(pl.Cannon.shells) or nil
      if shells then f:write('flight.payload.gun_rounds=', shells, '\n'); count = count + 1 end
      local missiles, items = 0, {}
      if type(pl.Stations) == 'table' then
        for _, st in pairs(pl.Stations) do
          if type(st) == 'table' and finite(st.count) and st.count > 0 then
            local w = type(st.weapon) == 'table' and st.weapon or nil
            local is_msl = w and w.level2 == 4
            if is_msl then missiles = missiles + math.floor(st.count) end
            local wname = nil
            if w and type(Export.LoGetNameByType) == 'function' then
              local okn, nm = pcall(Export.LoGetNameByType, w.level1, w.level2, w.level3, w.level4)
              if okn and type(nm) == 'string' and nm ~= '' then wname = nm end
            end
            wname = wname or (type(st.CLSID) == 'string' and st.CLSID ~= '' and st.CLSID) or 'store'
            local wup = clean(wname):upper()
            local is_tank = (not is_msl) and (
              (w and w.level3 == 43)
              or wup:find('FPU', 1, true) ~= nil
              or wup:find('TANK', 1, true) ~= nil
              or wup:find('PTB', 1, true) ~= nil
            )
            if not is_tank then
              items[#items + 1] = tostring(math.floor(st.count)) .. 'x' .. clean(wname)
            end
          end
        end
      end
      table.sort(items)
      f:write('flight.payload.missiles=', missiles, '\n'); count = count + 1
      local stores_str = (#items > 0 and table.concat(items, ', ') or 'none'):sub(1, 150)
      f:write('flight.payload.stores=', stores_str, '\n'); count = count + 1
    end
  end
  local emitters, lock, launch, best_rank, best_az = 0, false, false, -math.huge, nil
  local has_tws = false
  if type(Export.LoGetTWSInfo) == 'function' then
    local okt, tws = pcall(Export.LoGetTWSInfo)
    if okt and type(tws) == 'table' and type(tws.Emitters) == 'table' then
      has_tws = true
      for _, em in pairs(tws.Emitters) do
        if type(em) == 'table' then
          emitters = emitters + 1
          local sig = tostring(em.SignalType or ''):lower()
          local is_launch = sig:find('missile', 1, true) ~= nil or sig:find('launch', 1, true) ~= nil
          local is_lock = is_launch or sig == 'lock'
          if is_launch then launch = true end
          if is_lock then lock = true end
          local pri = finite(em.Priority) and em.Priority or (is_launch and 200 or (is_lock and 100 or 0))
          local rank = (is_launch and 1000000 or 0) + pri
          if (is_lock or is_launch) and rank >= best_rank and finite(em.Azimuth) then
            best_rank = rank
            best_az = (em.Azimuth * 57.2957795) % 360
          end
        end
      end
    end
  end
  local best_frame = 'relative'
  local wrote_mtype = false
  local okm, inc = pcall(incoming_missile, self_data, world_objs)
  if okm and type(inc) == 'table' and inc.count and inc.count > 0 then
    launch = true
    emitters = math.max(emitters, inc.count)
    if finite(inc.bearing_deg) then best_az = inc.bearing_deg; best_frame = 'relative' end
    f:write('flight.threat.missile_range_nm=', string.format('%.1f', inc.range_nm or 0), '\n'); count = count + 1
    if inc.name and inc.name ~= '' then
      f:write('flight.threat.missile_type=', inc.name, '\n'); count = count + 1; wrote_mtype = true
    end
  end
  local oks, shot = pcall(latest_player_shot)
  if oks and type(shot) == 'table' then
    launch = true
    emitters = math.max(emitters, 1)
    if not wrote_mtype and shot.weapon and shot.weapon ~= '' then
      f:write('flight.threat.missile_type=', shot.weapon, '\n'); count = count + 1
    end
    if shot.shooter and shot.shooter ~= '' then
      f:write('flight.threat.shot_shooter=', shot.shooter, '\n'); count = count + 1
    end
    f:write('flight.threat.shot_age_s=', string.format('%.1f', shot.age or 0), '\n'); count = count + 1
    if best_az == nil and finite(shot.bearing_deg) then
      best_az = shot.bearing_deg
      best_frame = 'compass'
    end
  end
  if has_tws or launch then
    f:write('flight.threat.emitters=', emitters, '\n'); count = count + 1
    f:write('flight.threat.radar_lock=', tostring(lock), '\n'); count = count + 1
    f:write('flight.threat.missile_launch=', tostring(launch), '\n'); count = count + 1
    if best_az then
      f:write('flight.threat.bearing_deg=', string.format('%.1f', best_az), '\n'); count = count + 1
      f:write('flight.threat.bearing_frame=', best_frame, '\n'); count = count + 1
    end
  end
  if type(Export.LoGetRoute) == 'function' then
    local okr, route = pcall(Export.LoGetRoute)
    if okr then flatten('route', route, 0) end
  end
  if count > 0 then
    f:write('flight.sample_model_time_s=', api.getModelTime(), '\n')
    f:write('flight.truncated=', tostring(count >= 400), '\n')
  end
end

local function refresh_tactical_file()
    if state.phase ~= "simulation" or api.isMultiplayer() or not net or not net.dostring_in then
      return false, "rejected: tactical unavailable"
    else
      local script = [[
        if not world or not world.getAirbases then return "" end
        _G._dcsctl_events = _G._dcsctl_events or {}
        if not _G._dcsctl_ev_installed and world and world.addEventHandler then
          _G._dcsctl_ev_installed = true
          world.addEventHandler({onEvent=function(self, e)
            if not e or not world.event then return end
            local id = e.id
            if id == world.event.S_EVENT_SHOT or id == world.event.S_EVENT_HIT or id == world.event.S_EVENT_DEAD then
              local ev = _G._dcsctl_events
              local ok1, init = pcall(function()
                return e.initiator and e.initiator.getName and e.initiator:getName() or ""
              end)
              local ok2, tgt = pcall(function()
                local t = e.target or (e.weapon and e.weapon.getTarget and e.weapon:getTarget())
                return t and t.getName and t:getName() or ""
              end)
              local ok3, wpn = pcall(function()
                return e.weapon and e.weapon.getTypeName and e.weapon:getTypeName() or ""
              end)
              local function sc(v) return tostring(v or ""):gsub("[\t\r\n]+", " ") end
              ev[#ev+1] = string.format(
                "%d\t%.1f\t%s\t%s\t%s", id, e.time or 0,
                sc(ok1 and init or ""), sc(ok2 and tgt or ""), sc(ok3 and wpn or "")
              )
              if #ev > 50 then table.remove(ev, 1) end
            end
          end})
        end
        local lines = {}
        local okpl, player = pcall(function() return world and world.getPlayer and world.getPlayer() end)
        if not okpl then player = nil end
        local okex, pex = pcall(function() return player and (not player.isExist or player:isExist()) end)
        if (not okex or not pex) and coalition and coalition.getPlayers then
          for _, s in ipairs({2, 1}) do
            local okp, pls = pcall(coalition.getPlayers, s)
            if okp and type(pls) == "table" and pls[1] and (not pls[1].isExist or pls[1]:isExist()) then
              player = pls[1]
              break
            end
          end
        end
        local okside, side = pcall(function() return player and player.getCoalition and player:getCoalition() or 2 end)
        side = (okside and side) or 2
        local okpn, pname = pcall(function() return player and player.getName and player:getName() or "" end)
        pname = (okpn and type(pname) == "string") and pname:gsub("[\t\r\n]+", " ") or ""
        lines[#lines+1] = pname ~= "" and ("PLAYER\t" .. tostring(side) .. "\t" .. pname)
          or ("PLAYER\t" .. tostring(side))
        if env and env.mission then
          pcall(function()
            local function rd(k)
              if type(k) ~= "string" or k == "" then return "" end
              local v = (env.getValueDictByKey and env.getValueDictByKey(k)) or k
              return type(v) == "string" and v or ""
            end
            local parts = {}
            local tkey = (side == 1) and env.mission.descriptionRedTask or env.mission.descriptionBlueTask
            local task = rd(tkey)
            local desc = rd(env.mission.descriptionText)
            if task ~= "" then parts[#parts+1] = task end
            if desc ~= "" and desc ~= task then parts[#parts+1] = desc end
            local brief = table.concat(parts, " | "):gsub("[%c\t]+", " "):gsub("%s+", " ")
            brief = brief:gsub("^%s+", ""):gsub("%s+$", "")
            if #brief > 480 then brief = brief:sub(1, 477) .. "..." end
            if brief ~= "" then lines[#lines+1] = "BRIEF\t" .. brief end
            local okgn, gname = pcall(function()
              local g = player and player.getGroup and player:getGroup()
              return g and g.getName and g:getName() or ""
            end)
            gname = (okgn and type(gname) == "string") and gname or ""
            local cname = (side == 1) and "red" or "blue"
            local ctbl = env.mission.coalition and env.mission.coalition[cname]
            local function emit_wp(lbl, x, y, z)
              if type(x) == "number" and x == x and type(z) == "number" and z == z then
                local alt = (type(y) == "number" and y == y) and y or 0
                local sl = tostring(lbl or "WP"):gsub("[\t\r\n]+", " "):sub(1, 40)
                lines[#lines+1] = string.format("WAYPOINT\t%s\t%.1f\t%.1f\t%.1f", sl, x, alt, z)
              end
            end
            local chosen, player_fb = nil, nil
            if ctbl and type(ctbl.country) == "table" then
              for _, country in pairs(ctbl.country) do
                for _, cat in ipairs({"plane", "helicopter"}) do
                  local grps = country[cat] and country[cat].group
                  if type(grps) == "table" then
                    for _, grp in pairs(grps) do
                      if gname ~= "" and rd(grp.name) == gname then
                        chosen = grp; break
                      end
                      if type(grp.units) == "table" then
                        for _, u in pairs(grp.units) do
                          if pname ~= "" and rd(u.name) == pname then
                            chosen = grp; break
                          end
                          if not player_fb and u.skill == "Player" then player_fb = grp end
                        end
                      end
                      if chosen then break end
                    end
                  end
                  if chosen then break end
                end
                if chosen then break end
              end
            end
            local grp = chosen or player_fb
            if grp then
              local pts = grp.route and grp.route.points
              if type(pts) == "table" then
                for idx, pt in ipairs(pts) do
                  local wlbl = rd(pt.name)
                  if wlbl == "" then wlbl = "WP" .. tostring(idx - 1) end
                  emit_wp(wlbl, pt.x, pt.alt, pt.y)
                end
              end
              if type(grp.NavTargetPoints) == "table" then
                for idx, ntp in ipairs(grp.NavTargetPoints) do
                  local nlbl = rd(ntp.text_comment)
                  if nlbl == "" then nlbl = "TP" .. tostring(idx) end
                  emit_wp(nlbl, ntp.x, 0, ntp.y)
                end
              end
            end
          end)
        end
        if coalition and coalition.getMainRefPoint then
          local okb, ref = pcall(coalition.getMainRefPoint, side)
          if okb and type(ref) == "table" and type(ref.x) == "number" and ref.x == ref.x
              and type(ref.z) == "number" and ref.z == ref.z then
            lines[#lines+1] = string.format("BULLSEYE\t%.1f\t%.1f", ref.x, ref.z)
          end
        end
        if coalition and coalition.getGroups then
          local seen = {}
          local okg, groups = pcall(coalition.getGroups, side)
          for _, grp in ipairs((okg and groups) or {}) do
            pcall(function()
              local ctrl = grp and grp.getController and grp:getController()
              if ctrl and ctrl.getDetectedTargets then
                for _, det in ipairs(ctrl:getDetectedTargets() or {}) do
                  pcall(function()
                    local obj = det and det.object
                    if obj and obj.isExist and obj:isExist() and obj.getName then
                      local nm = obj:getName()
                      if nm and not seen[nm] then
                        seen[nm] = true
                        local p = obj.getPoint and obj:getPoint() or {x=0,y=0,z=0}
                        local v = obj.getVelocity and obj:getVelocity() or {x=0,y=0,z=0}
                        local c = obj.getCoalition and obj:getCoalition() or 0
                        local tn = obj.getTypeName and obj:getTypeName() or ""
                        local function sc(s) return tostring(s or ""):gsub("[\t\r\n]+", " ") end
                        lines[#lines+1] = string.format("CONTACT\t%s\t%s\t%d\t%.1f\t%.1f\t%.1f\t%.1f\t%.1f\t%.1f",
                          sc(nm), sc(tn), c, p.x or 0, p.y or 0, p.z or 0, v.x or 0, v.y or 0, v.z or 0)
                      end
                    end
                  end)
                end
              end
            end)
          end
          local fr_list = {}
          local p_nm = ""
          local px, pz = 0, 0
          if player and player.getName then
            local okpn, v = pcall(function() return player:getName() end)
            if okpn and type(v) == "string" then p_nm = v end
          end
          if player and player.getPoint then
            local okpp, pp = pcall(function() return player:getPoint() end)
            if okpp and type(pp) == "table" then px, pz = pp.x or 0, pp.z or 0 end
          end
          for _, grp in ipairs((okg and groups) or {}) do
            pcall(function()
              local gcat = grp and grp.getCategory and grp:getCategory()
              if gcat == 0 or gcat == 1 then
                for _, u in ipairs((grp.getUnits and grp:getUnits()) or {}) do
                  if u and u.isExist and u:isExist() and u.inAir and u:inAir() and u.getName then
                    local nm = u:getName()
                    if nm and nm ~= "" and nm ~= p_nm and not seen[nm] then
                      seen[nm] = true
                      local p = u.getPoint and u:getPoint() or {x=0,y=0,z=0}
                      local v = u.getVelocity and u:getVelocity() or {x=0,y=0,z=0}
                      local tn = u.getTypeName and u:getTypeName() or ""
                      local dx, dz = (p.x or 0) - px, (p.z or 0) - pz
                      fr_list[#fr_list + 1] = {d2 = dx*dx + dz*dz, nm = nm, tn = tn, p = p, v = v}
                    end
                  end
                end
              end
            end)
          end
          table.sort(fr_list, function(a, b) return a.d2 < b.d2 end)
          local function sc_fr(s) return tostring(s or ""):gsub("[\t\r\n]+", " ") end
          local limit = #fr_list
          if limit > 16 then limit = 16 end
          for idx = 1, limit do
            local it = fr_list[idx]
            lines[#lines+1] = string.format(
              "CONTACT\t%s\t%s\t%d\t%.1f\t%.1f\t%.1f\t%.1f\t%.1f\t%.1f",
              sc_fr(it.nm), sc_fr(it.tn), side,
              it.p.x or 0, it.p.y or 0, it.p.z or 0,
              it.v.x or 0, it.v.y or 0, it.v.z or 0)
          end
        end
        if world and world.getAirbases then
          local oka, airbases = pcall(world.getAirbases)
          local ship_cat = (Airbase and Airbase.Category and Airbase.Category.SHIP) or 2
          local heli_cat = (Airbase and Airbase.Category and Airbase.Category.HELIPAD) or 1
          for _, ab in ipairs((oka and airbases) or {}) do
            pcall(function()
              if ab and (not ab.isExist or ab:isExist()) and ab.getCoalition and ab:getCoalition() == side then
                local p = ab.getPoint and ab:getPoint() or {x=0,y=0,z=0}
                local nm = ab.getName and ab:getName() or ""
                if nm ~= "" then
                  local cat = "AIRDROME"
                  if ab.getDesc then
                    local okd, desc = pcall(function() return ab:getDesc() end)
                    if okd and type(desc) == "table" then
                      local attrs = type(desc.attributes) == "table" and desc.attributes or nil
                      if attrs and attrs["Aircraft Carriers"] then
                        cat = "CARRIER"
                      elseif desc.category == ship_cat or (attrs and attrs["Ships"]) then
                        cat = "SHIP"
                      elseif desc.category == heli_cat then
                        cat = "HELIPAD"
                      end
                    end
                  end
                  nm = tostring(nm):gsub("[\t\r\n]+", " ")
                  lines[#lines+1] = string.format(
                    "AIRBASE\t%s\t%d\t%.1f\t%.1f\t%.1f\t%s",
                    nm, side, p.x or 0, p.y or 0, p.z or 0, cat
                  )
                end
              end
            end)
          end
        end
        for _, ev in ipairs(_G._dcsctl_events or {}) do
          lines[#lines+1] = "EVENT\t" .. ev
        end
        return table.concat(lines, "\n")
      ]]
      local function is_valid_tac(s)
        return type(s) == "string" and (
          s:match("^PLAYER\t") or s:match("^AIRBASE\t") or s:match("^CONTACT\t")
          or s:match("^BULLSEYE\t") or s:match("^EVENT\t") or s:match("^BRIEF\t")
        )
      end
      local ok, out = pcall(net.dostring_in, "mission", script)
      if not ok or not is_valid_tac(out) then
        ok, out = pcall(net.dostring_in, "server", script)
      end
      if ok and is_valid_tac(out) then
        local tf = io.open(dir .. "tactical.tsv.tmp", "w")
        if tf then
          tf:write("1\t", state.session, "\t", string.format("%.1f", api.getModelTime()), "\n", out, "\n")
          tf:close()
          local rm_t = os.remove(dir .. "tactical.tsv")
          if rm_t or not lfs.attributes(dir .. "tactical.tsv", "mode") then
            os.rename(dir .. "tactical.tsv.tmp", dir .. "tactical.tsv")
          end
          return true, "tactical ready"
        else
          return false, "rejected: tactical write failed"
        end
      else
        return false, "rejected: tactical failed"
      end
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
  write_flight(f)
  f:close()
  local rm_s = os.remove(status_path)
  if rm_s or not lfs.attributes(status_path, "mode") then
    os.rename(status_path .. ".tmp", status_path)
  end
end

local function poll()
  local f = io.open(request_path, "r")
  if not f then return end
  local line = f:read(257) or ""
  f:close()
  os.remove(request_path)
  local ver, session, seq, issued, cmd, arg = line:match(
    "^(%d+) ([%w%-]+) (%d+) ([%d%.]+) ([%w_]+) ?([%w_%.%-%:,]*)\n$")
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
      if cmd == "pause" then flight_step = nil end
      state.last = cmd .. " accepted"
    end
  elseif cmd == "shot" and arg:match("^[%w_%-]+$") and #arg <= 40 then
    api.makeScreenShot(arg)
    state.last = "shot " .. arg
  elseif cmd == "load" and arg:match("^[%w_%-]+$") and #arg <= 40 then
    local path = dir .. "stage\\" .. arg .. ".miz"
    if api.isMultiplayer() or not net or (not net.dostring_in and not net.load_mission)
        or not lfs or not lfs.attributes or lfs.attributes(path, "mode") ~= "file" then
      state.last = "rejected: load unavailable"
    else
      state.last = "load " .. arg .. " accepted"
      write_status()
      local loaded = false
      if net.dostring_in then
        local ok, res, ok_exec = pcall(
          net.dostring_in, "mission", string.format("a_load_mission(%q)", path)
        )
        loaded = ok and res ~= false and ok_exec ~= false
      end
      if not loaded and net.load_mission then
        pcall(net.load_mission, path)
      end
    end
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
    local known = number and number ~= 10023 and ((number >= 10000 and number <= 10035)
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
  elseif cmd == "step" then
    start_step(arg)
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
  elseif cmd == "view" then
    local id = tonumber(arg:match("^(%d+)$"))
    if state.phase ~= "simulation" or api.isMultiplayer() or not id or not allowed_views[id]
        or not Export or not Export.LoSetCommand then
      state.last = "rejected: view command unavailable"
    else
      Export.LoSetCommand(id)
      state.last = "view " .. tostring(id) .. " sent"
    end
  elseif cmd == "radio" then
    local ids = {}
    for tok in arg:gmatch("[^,]+") do
      local id = tonumber(tok:match("^(%d+)$"))
      if not id or not allowed_radio[id] or #ids >= 6 then
        ids = {}
        break
      end
      ids[#ids + 1] = id
    end
    if state.phase ~= "simulation" or api.isMultiplayer() or api.getPause()
        or #ids == 0 or not Export or not Export.LoSetCommand then
      state.last = "rejected: radio command unavailable"
    elseif radio_queue and radio_queue.session == state.session and #radio_queue.ids > 0 then
      if #radio_queue.ids + #ids > 18 then
        state.last = "rejected: radio queue full"
      else
        for _, id in ipairs(ids) do radio_queue.ids[#radio_queue.ids + 1] = id end
        state.last = "radio " .. arg .. " sent"
      end
    else
      local first = table.remove(ids, 1)
      Export.LoSetCommand(first)
      if #ids > 0 then
        radio_queue = {ids=ids, session=state.session, next_at=api.getRealTime() + 0.25}
      else
        radio_queue = nil
      end
      state.last = "radio " .. arg .. " sent"
    end
  elseif cmd == "tune" then
    local dev_s, hz_s, mod_s = arg:match("^(%d+),(%d+),(%d+)$")
    local dev_id, freq_hz, mod_i = tonumber(dev_s), tonumber(hz_s), tonumber(mod_s)
    if state.phase ~= "simulation" or api.isMultiplayer() or api.getPause()
        or not dev_id or dev_id < 1 or dev_id > 120
        or not freq_hz or freq_hz < 1000000 or freq_hz > 1500000000
        or (mod_i ~= 0 and mod_i ~= 1)
        or not Export or type(Export.GetDevice) ~= "function"
        or not Export.LoIsOwnshipExportAllowed then
      state.last = "rejected: tune unavailable"
    else
      local oka, allowed = pcall(Export.LoIsOwnshipExportAllowed)
      if not oka or not allowed then
        state.last = "rejected: tune export blocked"
      else
        local okd, dev = pcall(Export.GetDevice, dev_id)
        local okf, has_sf = pcall(function() return dev ~= nil and type(dev.set_frequency) == "function" end)
        if not okd or not okf or not has_sf then
          state.last = "rejected: radio device unavailable"
        else
          local in_range = true
          local okr, has_ir = pcall(function() return type(dev.is_frequency_in_range) == "function" end)
          if okr and has_ir then
            local okir, rv = pcall(function() return dev:is_frequency_in_range(freq_hz) end)
            if okir and rv == false then in_range = false end
          end
          if not in_range then
            state.last = "rejected: frequency out of range"
          else
            local radio_on = true
            local okon, on_v = pcall(function()
              if type(dev.is_on) == "function" then return dev:is_on() end
              return true
            end)
            if okon and on_v == false then radio_on = false end
            if not radio_on then
              state.last = "rejected: radio is off"
            else
              local ok_set = pcall(function() dev:set_frequency(freq_hz) end)
              pcall(function()
                if type(dev.set_modulation) == "function" then dev:set_modulation(mod_i) end
              end)
              radio_scan_cache = nil
              local want_mhz = freq_hz / 1000000.0
              local readback = want_mhz
              local okg, cur_f = pcall(function()
                return type(dev.get_frequency) == "function" and dev:get_frequency() or nil
              end)
              if okg and finite(cur_f) and cur_f > 0 then
                readback = cur_f >= 10000 and (cur_f / 1000000.0) or cur_f
              end
              if not ok_set then
                state.last = "rejected: tune failed"
              elseif math.abs(readback - want_mhz) > 0.025 then
                state.last = string.format("tune %d unchanged %.3f %s", dev_id, readback, mod_i == 1 and "FM" or "AM")
              else
                state.last = string.format("tune %d %.3f %s", dev_id, readback, mod_i == 1 and "FM" or "AM")
              end
            end
          end
        end
      end
    end
  elseif cmd == "highlight" then
    local hid, elem = arg:match("^(%d+)_([A-Za-z0-9_%-]+)$")
    hid = tonumber(hid)
    if state.phase ~= "simulation" or api.isMultiplayer() or not net or not net.dostring_in
        or not hid or hid < 1 or hid > 99 or not elem or #elem > 64 then
      state.last = "rejected: highlight unavailable"
    else
      if active_highlight and active_highlight.id ~= hid then
        pcall(net.dostring_in, "mission",
          'a_cockpit_remove_highlight(' .. tostring(active_highlight.id) .. ')')
      end
      pcall(net.dostring_in, "mission", 'a_cockpit_remove_highlight(' .. tostring(hid) .. ')')
      local ok, _, ok_exec = pcall(net.dostring_in, "mission",
        'a_cockpit_highlight(' .. tostring(hid) .. ', "' .. elem .. '", 0)')
      local applied = ok and ok_exec ~= false
      if applied then
        active_highlight = {id=hid, session=state.session, expires=api.getRealTime() + 12.0}
      end
      state.last = applied and ("highlight " .. tostring(hid) .. " " .. elem) or "rejected: highlight failed"
    end
  elseif cmd == "unhighlight" then
    local hid = tonumber(arg:match("^(%d+)$"))
    if state.phase ~= "simulation" or api.isMultiplayer() or not net or not net.dostring_in
        or not hid or hid < 1 or hid > 99 then
      state.last = "rejected: unhighlight unavailable"
    else
      local ok, _, ok_exec = pcall(net.dostring_in, "mission",
        'a_cockpit_remove_highlight(' .. tostring(hid) .. ')')
      local applied = ok and ok_exec ~= false
      if active_highlight and active_highlight.id == hid then active_highlight = nil end
      state.last = applied and ("unhighlight " .. tostring(hid)) or "rejected: unhighlight failed"
    end
  elseif cmd == "tactical" and arg == "" then
    local _, tmsg = refresh_tactical_file()
    state.last = tmsg
  elseif cmd == "spawn" then
    -- One passive AI aircraft ahead of the player (co-heading default or optional ,hot head-on).
    local typ, side, dist, aspect = arg:match("^([%w_%.%-]+),(%a+),(%d+),(%a+)$")
    if not typ then
      typ, side, dist = arg:match("^([%w_%.%-]+),(%a+),(%d+)$")
      aspect = ""
    end
    dist = tonumber(dist)
    local is_hot = (aspect == "hot")
    if state.phase ~= "simulation" or api.isMultiplayer() or not net or not net.dostring_in
        or not typ or #typ > 40 or (side ~= "hostile" and side ~= "friendly")
        or (aspect ~= "" and aspect ~= "hot" and aspect ~= "cold")
        or not dist or dist < 500 or dist > 115000 then
      state.last = "rejected: spawn unavailable"
    else
      local script = string.format([[
        local typ, hostile, dist, is_hot = %q, %s, %d, %s
        if not world or not coalition or not coalition.addGroup then return "" end
        local player = world.getPlayer and world.getPlayer()
        local okex, pex = pcall(function() return player and (not player.isExist or player:isExist()) end)
        if (not okex or not pex) and coalition.getPlayers then
          for _, s in ipairs({2, 1}) do
            local okp, pls = pcall(coalition.getPlayers, s)
            if okp and type(pls) == "table" and pls[1] and (not pls[1].isExist or pls[1]:isExist()) then
              player = pls[1]
              break
            end
          end
        end
        if not player or (player.isExist and not player:isExist()) then return "noplayer" end
        local pos = player:getPosition()
        local fx, fz = pos.x.x, pos.x.z
        local n = math.sqrt(fx * fx + fz * fz)
        if n < 0.01 then fx, fz = 1, 0 else fx, fz = fx / n, fz / n end
        local x, z = pos.p.x + fx * dist, pos.p.z + fz * dist
        local alt = math.max(pos.p.y, land.getHeight({x = x, y = z}) + 300)
        local v = player:getVelocity()
        local speed = math.max(150, math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z))
        local mine = player:getCoalition()
        local want = mine
        if hostile then want = (mine == 1) and 2 or 1 end
        local cid
        for _, id in pairs(country.id) do
          if coalition.getCountryCoalition(id) == want then cid = id break end
        end
        if not cid then return "nocountry" end
        _G._dcsctl_spawn_n = (_G._dcsctl_spawn_n or 0) + 1
        local name = "Joker-" .. typ .. "-" .. tostring(_G._dcsctl_spawn_n)
        local dfx, dfz = is_hot and -fx or fx, is_hot and -fz or fz
        local hdg = math.atan2(dfz, dfx)
        if hdg < 0 then hdg = hdg + 2 * math.pi end
        local function wp(px, pz)
          return {x = px, y = pz, alt = alt, alt_type = "BARO", speed = speed,
            type = "Turning Point", action = "Turning Point"}
        end
        local ok = pcall(coalition.addGroup, cid, Group.Category.AIRPLANE, {
          name = name, task = "CAP",
          route = {points = {wp(x, z), wp(x + dfx * 200000, z + dfz * 200000)}},
          units = {{name = name, type = typ, x = x, y = z, alt = alt, alt_type = "BARO",
            speed = speed, heading = hdg, skill = "Average",
            payload = {pylons = {}, fuel = 3000, flare = 0, chaff = 0, gun = 100}}},
        })
        local grp = ok and Group.getByName(name)
        if not grp or grp:getSize() < 1 then return "badtype" end
        local ctrl = grp:getController()
        if ctrl and AI and AI.Option then
          pcall(ctrl.setOption, ctrl, AI.Option.Air.id.ROE, AI.Option.Air.val.ROE.WEAPON_HOLD)
          pcall(ctrl.setOption, ctrl, AI.Option.Air.id.REACTION_ON_THREAT,
            AI.Option.Air.val.REACTION_ON_THREAT.NO_REACTION)
        end
        return "spawned " .. name
      ]], typ, side == "hostile" and "true" or "false", dist, is_hot and "true" or "false")
      local ok, out = pcall(net.dostring_in, "mission", script)
      if not ok or type(out) ~= "string" or out == "" then
        ok, out = pcall(net.dostring_in, "server", script)
      end
      if ok and type(out) == "string" and out:match("^spawned ") then
        state.last = out
      else
        state.last = "rejected: spawn " .. (ok and type(out) == "string" and out or "failed")
      end
    end
  else
    state.last = "rejected: unknown request"
  end
end

local function refresh_indicators_file()
  if state.phase ~= "simulation" or not Export or type(Export.LoIsOwnshipExportAllowed) ~= "function" then
    return
  end
  local oka, allowed = pcall(Export.LoIsOwnshipExportAllowed)
  if not oka or not allowed then return end
  local out_parts = {}
  local total = 0
  if net and type(net.dostring_in) == "function" then
    local script = [[
      local function compact_ind(raw)
        local out = {}
        local last_key = nil
        for ln in raw:gmatch('[^\r\n]+') do
          local s = ln:match('^%s*(.-)%s*$')
          if s ~= '' and not s:match('^%-+$') and s ~= 'children are {' and s ~= '}' then
            if last_key == nil then
              last_key = s
            elseif s:find('_', 1, true) or s:find('Placeholder', 1, true) or s:find('Origin', 1, true) then
              last_key = s
            else
              out[#out + 1] = last_key .. '=' .. s
              last_key = nil
            end
          end
        end
        return table.concat(out, '\n')
      end
      local res = {}
      if type(list_cockpit_params) == 'function' then
        local okp, ptxt = pcall(list_cockpit_params)
        if okp and type(ptxt) == 'string' and #ptxt > 0 then
          local prio = {}
          local keep = {}
          local ckeep = {}
          for ln in ptxt:gmatch('[^\r\n]+') do
            local low = ln:lower()
            if low:find('radar_contact_', 1, true) then
              if #ckeep < 24 then ckeep[#ckeep + 1] = ln:sub(1, 140) end
            elseif low:find('radar_mode', 1, true) or low:find('radar_stt_', 1, true)
                or low:find('radar_tdc_', 1, true) then
              if #prio < 24 then prio[#prio + 1] = ln:sub(1, 140) end
            elseif low:find('radar', 1, true) or low:find('elev', 1, true)
                or low:find('tws', 1, true) or low:find('rws', 1, true)
                or low:find('stt', 1, true) or low:find('lock', 1, true)
                or low:find('tdc', 1, true) or low:find('wcs', 1, true)
                or low:find('fcr', 1, true) or low:find('wpn', 1, true)
                or low:find('weap', 1, true) or low:find('hmd', 1, true)
                or low:find('master', 1, true) or low:find('range', 1, true)
                or low:find('td_box', 1, true) or low:find('td_alt', 1, true)
                or low:find('scan_zone', 1, true) or low:find('iff', 1, true)
                or low:find('acqusition', 1, true) or low:find('acquisition', 1, true)
                or low:find('friendly', 1, true) then
              if #keep < 64 then keep[#keep + 1] = ln:sub(1, 140) end
            end
          end
          for _, kl in ipairs(keep) do prio[#prio + 1] = kl end
          for _, cl in ipairs(ckeep) do prio[#prio + 1] = cl end
          if #prio > 0 then
            res[#res + 1] = '[PARAMS]\n' .. table.concat(prio, '\n')
          end
        end
      end
      if type(list_indication) == 'function' then
        for id = 0, 10 do
          local ok, txt = pcall(list_indication, id)
          if ok and type(txt) == 'string' and #txt > 0 then
            local c = compact_ind(txt)
            if #c > 0 then
              res[#res + 1] = '[IND ' .. tostring(id) .. ']\n' .. c:sub(1, 3500)
            end
          end
        end
      end
      return table.concat(res, '\n')
    ]]
    local ok, body = pcall(net.dostring_in, "export", script)
    if ok and type(body) == "string" and #body > 0 then
      out_parts[#out_parts + 1] = body:sub(1, 22000)
      total = #out_parts[1]
    end
  end
  if total == 0 and type(Export.list_indication) == "function" then
    for id = 0, 10 do
      local oki, txt = pcall(Export.list_indication, id)
      if oki and type(txt) == "string" and #txt > 0 and total < 14000 then
        local seg = "[IND " .. tostring(id) .. "]\n" .. txt:sub(1, 2000)
        out_parts[#out_parts + 1] = seg
        total = total + #seg
      end
    end
  end
  local tmp = indicators_path .. ".tmp"
  local f = io.open(tmp, "wb")
  if not f then return end
  f:write("session=", clean(state.session), "\n")
  f:write("aircraft=", clean(state.aircraft), "\n")
  f:write("model_time=", tostring(api.getModelTime()), "\n")
  if #out_parts > 0 then
    f:write(table.concat(out_parts, "\n"), "\n")
  end
  f:close()
  os.remove(indicators_path)
  os.rename(tmp, indicators_path)
end

local function reset_session_state(clear_step, phase)
  binding_catalogues, releases, missile_tracks = {}, {}, {}
  gaze_tracks = {}
  radio_queue, eject_queue, carrier_track, airfield_cache = nil, nil, nil, nil
  radio_scan_cache, station_scan_cache, weather_cache = nil, nil, nil
  radio_messages = {}
  last_cam_udp = -1
  cam_fov_failed = false
  if cam_udp_sock == nil then cam_udp_init_tried = false end
  next_tac_poll = 0
  next_ind_poll = 0
  if clear_step then flight_step = nil end
  clear_active_highlight()
  generation = generation + 1
  state.session = boot .. "-" .. tostring(generation)
  state.request_seq = 0
  if phase then
    state.phase = phase
    state.aircraft = ""
    next_ac_check = 0
  end
end

local cb = {}
function cb.onSimulationFrame()
  local now = api.getRealTime()
  if state.phase == "simulation" and (now < last_cam_udp or (now - last_cam_udp) >= 0.016) then
    last_cam_udp = now
    pcall(emit_camera_udp, now)
  end
  if state.phase == "simulation" and now >= next_ac_check then
    next_ac_check = now + 0.25
    local ok, data = false, nil
    if Export and Export.LoGetSelfData then
      ok, data = pcall(Export.LoGetSelfData)
    end
    local aircraft = ok and type(data) == "table" and data.Name or ""
    if aircraft ~= state.aircraft then
      if state.aircraft ~= "" then reset_session_state(false, nil) end
      state.aircraft = aircraft
      pcall(write_status)
    end
  end
  pcall(release_binding)
  pcall(finish_step)
  pcall(step_radio_queue)
  pcall(step_eject_queue)
  pcall(step_highlight_expiry)
  if state.phase == "simulation" and not api.isMultiplayer() and not api.getPause()
      and now >= next_tac_poll then
    next_tac_poll = now + 0.5
    pcall(refresh_tactical_file)
  end
  if state.phase == "simulation" and not api.getPause() and now >= next_ind_poll then
    next_ind_poll = now + 0.25
    pcall(refresh_indicators_file)
  end
  if now < next_poll then return end
  next_poll = now + 0.25
  local ok, err = pcall(poll)
  if not ok then state.last = "request failed: " .. clean(err):sub(1,160) end
  pcall(write_status)
end
function cb.onMissionLoadBegin()
  menu_open = true
  reset_session_state(true, "loading")
  next_poll = 0
  pcall(write_status)
end
function cb.onMissionLoadEnd() state.phase = "loaded"; state.mission = api.getMissionName(); pcall(write_status) end
function cb.onSimulationStart()
  state.phase = "simulation"
  menu_open = false
  last_cam_udp = -1
  cam_fov_failed = false
  if cam_udp_sock == nil then cam_udp_init_tried = false end
  next_ac_check = 0
  next_tac_poll = 0
  next_ind_poll = 0
  pcall(write_status)
end
function cb.onSimulationStop()
  menu_open = true
  reset_session_state(true, "menu")
  pcall(write_status)
end
local function flush_menu_state()
  pcall(write_status)
  local okr, rt = pcall(api.getRealTime)
  pcall(emit_camera_udp, okr and finite(rt) and rt or 0)
end
function cb.onSimulationPause()
  flush_menu_state()
end
function cb.onSimulationResume()
  menu_open = false
  flush_menu_state()
end
function cb.onShowGameMenu(show)
  if type(show) == "boolean" then
    menu_open = show
  else
    menu_open = true
  end
  flush_menu_state()
end
function cb.onShowBriefing(show)
  if type(show) == "boolean" then
    menu_open = show
  else
    menu_open = true
  end
  flush_menu_state()
end
function cb.onShowPool(show)
  if type(show) == "boolean" then
    menu_open = show
  else
    menu_open = true
  end
  flush_menu_state()
end
function cb.onRadioMessage(msg, _duration, subtitles, _sub_duration)
  pcall(record_radio_message, "radio", msg, subtitles)
end
function cb.onTriggerMessage(msg, _duration, _clear_view)
  pcall(record_radio_message, "trigger", msg, nil)
end
function cb.onChatMessage(msg, _from_id)
  pcall(record_radio_message, "chat", msg, nil)
end
api.setUserCallbacks(cb)
pcall(write_status)
