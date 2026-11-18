# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the actual supplementary hook in Lua 5.1 against synthetic DCS APIs."""

from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def lua() -> Any:
    runtime = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    runtime.execute(r"""
      files = {}; now = 10; multiplayer = false; paused = true; quit = false; shots = {}
      os.time = function() return 1234 end
      os.remove = function(path) files[path] = nil; return true end
      os.rename = function(a, b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {writedir = function() return 'test/' end, mkdir = function() end}
      io.open = function(path, mode)
        if mode == 'r' and not files[path] then return nil end
        if mode == 'w' then files[path] = '' end
        return {
          read = function(self, n) return files[path]:sub(1,n) end,
          write = function(self, ...)
            for _, v in ipairs({...}) do files[path] = files[path] .. tostring(v) end
          end,
          close = function() end
        }
      end
      Sim = {
        getRealTime = function() return now end,
        getModelTime = function() return paused and 0 or now end,
        getPause = function() return paused end,
        setPause = function(value) paused = value end,
        isMultiplayer = function() return multiplayer end,
        exitProcess = function() quit = true end,
        makeScreenShot = function(name) table.insert(shots,name) end,
        getMissionName = function() return 'Synthetic Mission' end,
        setUserCallbacks = function(value) callbacks = value end
      }
      Export = { LoGetSelfData = function() return {Name='F-15C'} end }
      function request(text)
        files['test/dcsctl\\request.txt'] = text
        now = now + 1
        callbacks.onSimulationFrame()
        return files['test/dcsctl\\status.txt']
      end
    """)
    source = Path("src/dcsctl/lua/dcsctl-hook.lua").read_text(encoding="utf-8")
    runtime.execute(source)
    assert runtime.lua_version == (5, 1)
    return runtime


def test_valid_requests_and_replay(lua: Any) -> None:
    status = lua.globals().request("1 1234-10000-0 1 10 unpause\n")
    assert "unpause accepted" in status
    assert not lua.globals().paused
    status = lua.globals().request("1 1234-10000-0 1 11 pause\n")
    assert "replayed" in status
    assert not lua.globals().paused
    assert "pause accepted" in lua.globals().request("1 1234-10000-0 2 12 pause\n")
    assert lua.globals().paused


@pytest.mark.parametrize(
    "wire",
    [
        "quit\n",
        "2 1234-10000-0 1 10 quit\n",
        "1 wrong 1 10 quit\n",
        "1 1234-10000-0 1 1 quit\n",
        "1 1234-10000-0 1 100 quit\n",
        "1 1234-10000-0 1 10 quit extra\n",
        "x" * 1000,
        "1 1234-10000-0 1 10 shot ../secret\n",
        "1 1234-10000-0 2147483648 10 quit\n",
    ],
)
def test_rejected_requests_have_no_effects(lua: Any, wire: str) -> None:
    assert "rejected" in lua.globals().request(wire)
    assert not lua.globals().quit
    assert lua.globals().paused
    assert len(lua.globals().shots) == 0


def test_multiplayer_rejects_pause_and_unpause(lua: Any) -> None:
    lua.globals().multiplayer = True
    assert "rejected: multiplayer" in lua.globals().request("1 1234-10000-0 1 10 unpause\n")
    assert lua.globals().paused


def test_shot_quit_and_session_switch(lua: Any) -> None:
    assert "shot cockpit" in lua.globals().request("1 1234-10000-0 1 10 shot cockpit\n")
    assert lua.globals().shots[1] == "cockpit"
    lua.globals().callbacks.onMissionLoadBegin()
    assert "rejected" in lua.globals().request("1 1234-10000-0 2 11 quit\n")
    assert not lua.globals().quit
    lua.globals().request("1 1234-10000-1 1 12 quit\n")
    assert lua.globals().quit


def test_hook_api_failure_is_contained(lua: Any) -> None:
    lua.execute("Sim.setPause = function() error('synthetic failure') end")
    assert "request failed" in lua.globals().request("1 1234-10000-0 1 10 unpause\n")
    assert lua.globals().paused


@pytest.mark.parametrize("allowed", [True, False])
def test_navlights_respects_export_permission(lua: Any, allowed: bool) -> None:
    lua.globals().allowed = allowed
    lua.execute("""
      paused = false; calls = 0
      Export.LoIsOwnshipExportAllowed = function() return allowed end
      Export.LoSetCommand = function(command)
        assert(command == 175); calls = calls + 1
      end
      callbacks.onSimulationStart()
    """)
    lua.globals().request("1 1234-10000-0 1 10 navlights\n")
    assert lua.globals().calls == (1 if allowed else 0)
