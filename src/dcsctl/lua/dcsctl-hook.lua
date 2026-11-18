-- SPDX-License-Identifier: GPL-3.0-or-later
-- dcsctl bridge hook (protocol 1). Installed by `dcsctl bridge install` into
-- <Saved Games>\DCS\Scripts\Hooks\. It runs in DCS's GUI hook environment and only:
--   * writes lifecycle status to <Saved Games>\DCS\dcsctl\status.txt (key=value lines);
--   * reads one request line from <Saved Games>\DCS\dcsctl\request.txt and deletes it.
-- Wire: "1 <session> <sequence> <real_time> <command>\n", at most 256 bytes, TTL 5s.
-- Commands: pause/unpause (SP), shot <name> (game render), quit, navlights (F-15C SP).
-- Screenshot names: [A-Za-z0-9_-]{1,40}. Request text is never evaluated.
-- Only documented API is used (DCS install API\Sim_ControlAPI.md): setUserCallbacks,
-- setPause, exitProcess, makeScreenShot, isMultiplayer, getMissionName, getModelTime,
-- getRealTime, Export.LoGetSelfData, Export.LoSetCommand, Export.LoIsOwnshipExportAllowed.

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
    "^(%d+) ([%w%-]+) (%d+) ([%d%.]+) ([%w_]+) ?([%w_%-]*)\n$")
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
  if now < next_poll then return end
  next_poll = now + 0.5
  if state.phase == "simulation" and state.aircraft == "" and Export and Export.LoGetSelfData then
    local ok, data = pcall(Export.LoGetSelfData)
    if ok and type(data) == "table" and data.Name then state.aircraft = data.Name end
  end
  local ok = pcall(poll)
  if not ok then state.last = "request failed" end
  write_status()
end
function cb.onMissionLoadBegin()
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
