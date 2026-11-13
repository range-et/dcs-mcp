-- SPDX-License-Identifier: GPL-3.0-or-later
-- dcsctl bridge hook (exploration build). Installed by `dcsctl bridge install` into
-- <Saved Games>\DCS\Scripts\Hooks\. It runs in DCS's GUI hook environment and only:
--   * writes lifecycle status to <Saved Games>\DCS\dcsctl\status.txt (key=value lines);
--   * reads one request line from <Saved Games>\DCS\dcsctl\request.txt and deletes it.
-- Accepted requests: "unpause" (single player only), "shot <name>" (game-render screenshot,
-- name [A-Za-z0-9_-]{1,40}) and "quit". Nothing else runs; request text is never evaluated.
-- Only documented API is used (DCS install API\Sim_ControlAPI.md): setUserCallbacks,
-- setPause, exitProcess, makeScreenShot, isMultiplayer, getMissionName, getModelTime,
-- getRealTime, Export.LoGetSelfData.

local api = Sim or DCS
local dir = lfs.writedir() .. "dcsctl\\"
lfs.mkdir(dir)
local status_path = dir .. "status.txt"
local request_path = dir .. "request.txt"
local state = { phase = "menu", mission = "", aircraft = "", last = "started", seq = 0 }
local next_poll = 0

local function clean(v)
  return (tostring(v or ""):gsub("[\r\n=]", " "))
end

local function write_status()
  state.seq = state.seq + 1
  local f = io.open(status_path .. ".tmp", "w")
  if not f then return end
  f:write("seq=", state.seq, "\n", "phase=", state.phase, "\n")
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
  local line = f:read("*l") or ""
  f:close()
  os.remove(request_path)
  local cmd, arg = line:match("^%s*(%a+)%s*(.-)%s*$")
  if cmd == "quit" then
    state.last = "quit accepted"
    write_status()
    api.exitProcess()
  elseif cmd == "unpause" then
    if api.isMultiplayer() then
      state.last = "rejected: multiplayer"
    else
      api.setPause(false)
      state.last = "unpause accepted"
    end
  elseif cmd == "shot" and arg:match("^[%w_%-]+$") and #arg <= 40 then
    api.makeScreenShot(arg)
    state.last = "shot " .. arg
  else
    state.last = "rejected: unknown request"
  end
  write_status()
end

local cb = {}
function cb.onSimulationFrame()
  local now = os.clock()
  if now < next_poll then return end
  next_poll = now + 0.5
  if state.phase == "simulation" and state.aircraft == "" and Export and Export.LoGetSelfData then
    local ok, data = pcall(Export.LoGetSelfData)
    if ok and type(data) == "table" and data.Name then state.aircraft = data.Name end
  end
  poll()
  write_status()
end
function cb.onMissionLoadBegin() state.phase = "loading"; write_status() end
function cb.onMissionLoadEnd() state.phase = "loaded"; state.mission = api.getMissionName(); write_status() end
function cb.onSimulationStart() state.phase = "simulation"; write_status() end
function cb.onSimulationStop() state.phase = "menu"; state.aircraft = ""; write_status() end
api.setUserCallbacks(cb)
write_status()
