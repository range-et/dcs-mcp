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
    source = (Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua").read_text(
        encoding="utf-8"
    )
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


def gear_ready(lua: Any) -> None:
    lua.execute("""
      paused = false; gear_position = 0.5; speed = 100; agl = 1000; commands = {}
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoGetMechInfo = function() return {gear={value=gear_position,status='moving'}} end
      Export.LoGetIndicatedAirSpeed = function() return speed end
      Export.LoGetAltitudeAboveGroundLevel = function() return agl end
      Export.LoSetCommand = function(command) table.insert(commands,command) end
      callbacks.onSimulationStart()
    """)


def test_explicit_gear_commands_report_observed_not_requested_position(lua: Any) -> None:
    gear_ready(lua)
    status = lua.globals().request("1 1234-10000-0 1 10 gear up\n")
    assert "gear up accepted" in status
    assert "gear_position=0.5" in status
    assert "gear_capability=F-15C-v1" in status
    assert lua.globals().commands[1] == 430
    lua.globals().request("1 1234-10000-0 2 11 gear down\n")
    assert lua.globals().commands[2] == 431
    lua.globals().gear_position = 1
    lua.globals().request("1 1234-10000-0 3 12 gear down\n")
    assert len(lua.globals().commands) == 2


@pytest.mark.parametrize(
    ("change", "direction"),
    [
        ("paused = true", "up"),
        ("multiplayer = true", "down"),
        ("speed = 129", "down"),
        ("agl = 4", "up"),
        ("gear_position = 0/0", "up"),
        ("Export.LoIsOwnshipExportAllowed = function() return false end", "up"),
        ("Export.LoGetSelfData = function() return {Name='F-16C'} end", "up"),
        ("Export.LoGetMechInfo = nil", "up"),
    ],
)
def test_gear_guards_send_nothing(lua: Any, change: str, direction: str) -> None:
    gear_ready(lua)
    lua.execute(change)
    assert "rejected" in lua.globals().request(f"1 1234-10000-0 1 10 gear {direction}\n")
    assert len(lua.globals().commands) == 0


def test_optional_gear_export_error_does_not_break_status(lua: Any) -> None:
    gear_ready(lua)
    lua.execute("Export.LoGetMechInfo = function() error('unavailable') end")
    status = lua.globals().request("1 1234-10000-0 1 10 pause\n")
    assert "pause accepted" in status
    assert "gear_capability" not in status


def native_ready(lua: Any) -> None:
    gear_ready(lua)
    lua.execute("""
      package.loaded['Input.Data'] = {
        getProfileNameByUnitName = function(name) return name end,
        getProfileKeyCommands = function(profile) return {
          {hash='d100u101',name='Synthetic press',category='Systems',down=100,up=101},
          {hash='d102',name='Synthetic toggle',category='Systems',down=102},
          {hash='d430',name='Gear up',category='Systems',down=430},
          {hash='d3001cd7',name='Device switch',down=3001,cockpit_device_id=7}
        } end,
        getProfileAxisCommands = function(profile) return {} end
      }
    """)


def cockpit_ready(lua: Any, aircraft: str, name: str, value: float) -> None:
    native_ready(lua)
    lua.globals().test_aircraft = aircraft
    lua.globals().binding_name = name
    lua.globals().binding_value = value
    lua.execute("""
      device_calls = {}
      Export.LoGetSelfData = function() return {Name=test_aircraft} end
      Export.GetDevice = function(id) return {
        SetCommand = function(self, command, value)
          table.insert(device_calls, {id, command, value})
        end
      } end
      binding = {hash='device',name=binding_name,down=3004,
        cockpit_device_id=12,value_down=binding_value}
      package.loaded['Input.Data'].getProfileKeyCommands = function() return {binding} end
    """)


@pytest.mark.parametrize(
    "aircraft", ["P-51D", "P-51D-30-NA", "TF-51D", "F-14B", "F-14A-135-GR", "F-14BU"]
)
@pytest.mark.parametrize(
    ("kind", "value"), [("up", 0.2), ("down", 0.1), ("Flaps Up", 1.0), ("Flaps Down", 0.0)]
)
def test_reviewed_device_controls_preserve_installed_command(
    lua: Any, aircraft: str, kind: str, value: float
) -> None:
    name = (
        kind
        if kind.startswith("Flaps")
        else (("Gears " if aircraft.startswith("F-14") else "Landing Gear ") + kind.title())
    )
    cockpit_ready(lua, aircraft, name, value)
    assert "ready" in lua.globals().request(f"1 1234-10000-0 1 10 catalog {aircraft}\n")
    assert "requires cockpit" not in lua.globals().files[f"test/dcsctl\\catalog-{aircraft}.tsv"]
    assert "bind device sent" in lua.globals().request("1 1234-10000-0 2 11 bind device\n")
    assert list(lua.globals().device_calls[1].values()) == [12, 3004, value]
    assert len(lua.globals().commands) == 0


@pytest.mark.parametrize(
    "change",
    [
        "binding.name='Unknown'",
        "test_aircraft='F-15C'",
        "binding.disabled=true",
        "binding.up=3004",
        "binding.pressed=3004",
        "binding.down=2001",
        "binding.cockpit_device_id=0",
        "binding.cockpit_device_id=256",
        "binding.cockpit_device_id=1.5",
        "binding.value_down=2",
        "binding.value_down=nil",
        "binding.down=3004.5",
        "Export.GetDevice=nil",
        "Export.GetDevice=function() return nil end",
        "Export.GetDevice=function() return {} end",
        "paused=true",
        "multiplayer=true",
        "Export.LoIsOwnshipExportAllowed=function() return false end",
    ],
)
def test_device_controls_reject_unsupported_or_blocked_execution(lua: Any, change: str) -> None:
    cockpit_ready(lua, "P-51D", "Landing Gear Up", 0.2)
    lua.execute(change)
    aircraft = lua.globals().test_aircraft
    lua.globals().request(f"1 1234-10000-0 1 10 catalog {aircraft}\n")
    status = lua.globals().request("1 1234-10000-0 2 11 bind device\n")
    assert "bind device sent" not in status
    assert len(lua.globals().device_calls) == 0
    assert len(lua.globals().commands) == 0


def test_native_catalogue_and_bounded_release(lua: Any) -> None:
    native_ready(lua)
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    catalog = lua.globals().files["test/dcsctl\\catalog-F-15C.tsv"]
    assert "Synthetic press" in catalog
    assert "use gear up" in catalog
    assert "requires cockpit device" in catalog
    assert "pending release" in lua.globals().request("1 1234-10000-0 2 11 bind d100u101\n")
    assert lua.globals().commands[1] == 100
    lua.execute("now = now + 0.3; callbacks.onSimulationFrame()")
    assert lua.globals().commands[2] == 101
    lua.globals().request("1 1234-10000-0 3 12 bind d102\n")
    assert lua.globals().commands[3] == 102


@pytest.mark.parametrize("hash_value", ["d430", "d3001cd7", "unknown"])
def test_native_unknown_and_device_commands_do_not_execute(lua: Any, hash_value: str) -> None:
    native_ready(lua)
    lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.globals().request(f"1 1234-10000-0 2 11 bind {hash_value}\n")
    assert len(lua.globals().commands) == 0


def test_native_release_does_not_cross_session(lua: Any) -> None:
    native_ready(lua)
    lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.globals().request("1 1234-10000-0 2 11 bind d100u101\n")
    lua.globals().callbacks.onMissionLoadBegin()
    lua.execute("now = now + 1; callbacks.onSimulationFrame()")
    assert len(lua.globals().commands) == 1


@pytest.mark.parametrize("replacement", ["{Name='P-51D'}", "nil"])
def test_aircraft_switch_changes_session_and_abandons_pending_release(
    lua: Any, replacement: str
) -> None:
    native_ready(lua)
    lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.globals().request("1 1234-10000-0 2 11 bind d100u101\n")
    lua.execute(f"Export.LoGetSelfData = function() return {replacement} end")
    lua.execute("now = now + 1; callbacks.onSimulationFrame()")
    status = lua.globals().request("1 1234-10000-0 3 12 bind d102\n")
    assert "session=1234-10000-1" in status
    assert "aircraft=F-15C" not in status
    assert "rejected" in status
    assert len(lua.globals().commands) == 1


def test_native_catalogue_initializes_profiles_and_uses_variant_unit_name(lua: Any) -> None:
    native_ready(lua)
    lua.execute("""
      local input = package.loaded['Input.Data']
      initialized = false; created = false
      input.getProfileNameByUnitName = function(name)
        assert(name == 'mig-29c'); if created then return 'MiG29S profile' end
      end
      input.initialize = function(user, system) initialized = true end
      input.createProfile = function(info) created = true end
      package.loaded['Input.ProfileDatabase'] = {
        createDefaultProfilesSet = function(path, profiles) return {{name='synthetic'}} end
      }
      Sim.getInputProfiles = function() return {} end
    """)
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog MiG-29S\n")
    assert lua.globals().initialized
    assert lua.globals().created


@pytest.mark.parametrize(
    ("aircraft", "argument", "allowed"),
    [
        ("F-14B", "10010_1.000000", True),
        ("F-15C", "10010_1.000000", False),
        ("F-14B", "10099_1", False),
        ("F-14B", "10010_1.1", False),
        ("F-14B", "10036_0.5", False),
        ("F-14BU", "10036_0.5", True),
    ],
)
def test_jester_fixed_allowlist(lua: Any, aircraft: str, argument: str, allowed: bool) -> None:
    gear_ready(lua)
    lua.globals().test_aircraft = aircraft
    lua.execute("Export.LoGetSelfData = function() return {Name=test_aircraft} end")
    lua.globals().request(f"1 1234-10000-0 1 10 jester {argument}\n")
    assert len(lua.globals().commands) == int(allowed)


@pytest.mark.parametrize("aircraft", ["F-15C", "P-51D", "F-14B"])
def test_axis_dispatch_preserves_value_without_automatic_neutral(lua: Any, aircraft: str) -> None:
    native_ready(lua)
    lua.globals().test_aircraft = aircraft
    lua.execute("""
      Export.LoGetSelfData = function() return {Name=test_aircraft} end
      Export.LoSetCommand = function(command,value)
        table.insert(commands,command); axis_value = value
      end
    """)
    lua.globals().request(f"1 1234-10000-0 1 10 catalog {aircraft}\n")
    result = lua.globals().request("1 1234-10000-0 2 11 axis axis_a2004cdnil_-0.500000\n")
    assert "sent" in result
    assert lua.globals().commands[1] == 2004
    assert lua.globals().axis_value == -0.5
    lua.execute("now = now + 1; callbacks.onSimulationFrame()")
    assert len(lua.globals().commands) == 1


@pytest.mark.parametrize(
    ("wire", "change"),
    [
        ("axis axis_a2004cdnil_1.1", ""),
        ("axis axis_a9999cdnil_0", ""),
        ("axis d102_0", ""),
        ("bind axis_a2004cdnil", ""),
        ("axis axis_a2004cdnil_0", "paused = true"),
        ("axis axis_a2004cdnil_0", "multiplayer = true"),
    ],
)
def test_axis_refuses_invalid_or_unavailable_dispatch(lua: Any, wire: str, change: str) -> None:
    native_ready(lua)
    lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.execute(change)
    assert "failed" in lua.globals().request(f"1 1234-10000-0 2 11 {wire}\n")
    assert len(lua.globals().commands) == 0


def test_catalogue_exports_formatted_keyboard_and_hotas_combos(lua: Any) -> None:
    cockpit_ready(lua, "F-14B", "Catapult Salute", 1.0)
    lua.execute("""
      binding.combos = {
        Keyboard = {{key='U', reformers={'LShift'}}},
        ['Radiomaster TX16S Joystick {BB74-11}'] = {{key='JOY_BTN5'}}
      }
    """)
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog F-14B\n")
    tsv = lua.globals().files["test/dcsctl\\catalog-F-14B.tsv"]
    assert "LShift+U; TX16S: JOY_BTN5" in tsv
    assert "bind device sent" in lua.globals().request("1 1234-10000-0 2 11 bind device\n")


def test_highlight_unhighlight_and_tactical_in_single_player(lua: Any) -> None:
    lua.execute("""
      mission_calls = {}
      net = {
        dostring_in = function(env, code)
          table.insert(mission_calls, {env=env, code=code})
          if code:find('a_cockpit_highlight') or code:find('a_cockpit_remove_highlight') then
            return ''
          end
          return (
            'CONTACT\\tBandit-1\\tMiG-29A\\t1\\t10000.0\\t5000.0\\t0.0\\t200.0\\t0.0\\t0.0\\n'
            .. 'AIRBASE\\tKutaisi\\t2\\t5000.0\\t50.0\\t0.0'
          )
        end
      }
      callbacks.onSimulationStart()
    """)
    assert "highlight 1 PNT_BATTERY" in lua.globals().request(
        "1 1234-10000-0 1 10 highlight 1_PNT_BATTERY\n"
    )
    assert "unhighlight 1" in lua.globals().request("1 1234-10000-0 2 11 unhighlight 1\n")
    assert "tactical ready" in lua.globals().request("1 1234-10000-0 3 12 tactical\n")
    tsv = lua.globals().files["test/dcsctl\\tactical.tsv"]
    assert "CONTACT\tBandit-1\tMiG-29A" in tsv
    assert "AIRBASE\tKutaisi" in tsv

    # Reject invalid highlight IDs, bad element names, and multiplayer.
    assert "rejected: highlight" in lua.globals().request("1 1234-10000-0 4 13 highlight 0_BAD\n")
    assert "rejected: unhighlight" in lua.globals().request("1 1234-10000-0 5 14 unhighlight 100\n")
    lua.globals().multiplayer = True
    assert "rejected: tactical" in lua.globals().request("1 1234-10000-0 6 15 tactical\n")


@pytest.mark.parametrize(
    ("aircraft", "control_name"),
    [
        ("F-14B", "Radar - STT Lock Enemy Ahead"),
        ("F-14B", "Radar - Break Lock"),
        ("F-14B", "Radar - TWS Mode"),
        ("F-14B", "Radar - Range 100"),
        ("F-14B", "Nav - Set Steerpoint Home Base"),
    ],
)
def test_f14_jester_direct_device_bindings_allowed_and_dispatched(
    lua: Any, aircraft: str, control_name: str
) -> None:
    cockpit_ready(lua, aircraft, control_name, 1.0)
    lua.execute("binding.cockpit_device_id = 62; binding.down = 3585")
    assert "ready" in lua.globals().request(f"1 1234-10000-0 1 10 catalog {aircraft}\n")
    tsv = lua.globals().files[f"test/dcsctl\\catalog-{aircraft}.tsv"]
    assert f"device\t{control_name}\t\t\t" in tsv
    assert "bind device sent" in lua.globals().request("1 1234-10000-0 2 11 bind device\n")
    assert lua.globals().device_calls[1][1] == 62
    assert lua.globals().device_calls[1][2] == 3585
    assert lua.globals().device_calls[1][3] == 1.0


@pytest.mark.parametrize(
    ("aircraft", "control_name", "device_id", "action_id"),
    [
        ("F-14B", "Target designate fwd / PAL", 55, 3144),
        ("FA-18C_hornet", "Throttle Designator Controller - Depress", 13, 3022),
        ("FA-18C_hornet", "Undesignate/Nose Wheel Steer Switch", 13, 3001),
        ("FA-18C_hornet", "Sensor Control Switch - Fwd", 13, 3011),
        ("F-16C_50", "ICP Master Mode Button - A-A", 17, 3001),
    ],
)
def test_momentary_cockpit_device_bindings_press_and_release(
    lua: Any, aircraft: str, control_name: str, device_id: int, action_id: int
) -> None:
    cockpit_ready(lua, aircraft, control_name, 1.0)
    lua.execute(
        f"binding.cockpit_device_id = {device_id}; binding.down = {action_id}; "
        f"binding.up = {action_id}; binding.value_up = 0.0"
    )
    assert "ready" in lua.globals().request(f"1 1234-10000-0 1 10 catalog {aircraft}\n")
    assert "bind device pending release" in lua.globals().request(
        "1 1234-10000-0 2 11 bind device\n"
    )
    assert len(lua.globals().device_calls) == 1
    assert lua.globals().device_calls[1][3] == 1.0
    lua.execute("now = now + 0.6; callbacks.onSimulationFrame()")
    assert len(lua.globals().device_calls) == 2
    assert lua.globals().device_calls[2][1] == device_id
    assert lua.globals().device_calls[2][2] == action_id
    assert lua.globals().device_calls[2][3] == 0.0
    assert "sent and released" in lua.globals().files["test/dcsctl\\status.txt"]


def test_safe_family_categories_unlock_string_category(lua: Any) -> None:
    cockpit_ready(lua, "F-14B", "Gun rate toggle", 1.0)
    lua.execute(
        "binding.category = 'ACM Panel'; binding.cockpit_device_id = 55; binding.down = 3130"
    )
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog F-14B\n")
    assert "bind device sent" in lua.globals().request("1 1234-10000-0 2 11 bind device\n")


def test_safe_family_categories_unlock_table_category(lua: Any) -> None:
    cockpit_ready(lua, "FA-18C_hornet", "UFC Option Select Pushbutton 1", 1.0)
    lua.execute(
        "binding.category = {'Instrument Panel', 'UFC'}; binding.cockpit_device_id = 25; "
        "binding.down = 3010; binding.up = 3010; binding.value_up = 0.0"
    )
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog FA-18C_hornet\n")
    assert "bind device pending release" in lua.globals().request(
        "1 1234-10000-0 2 11 bind device\n"
    )


def test_clickable_aircraft_explicit_gear_allowed_while_toggle_and_fc3_gated(lua: Any) -> None:
    cockpit_ready(lua, "FA-18C_hornet", "Landing Gear Control Handle - DOWN", 1.0)
    lua.execute("binding.cockpit_device_id = nil; binding.down = 431; binding.up = nil")
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog FA-18C_hornet\n")
    tsv = lua.globals().files["test/dcsctl\\catalog-FA-18C_hornet.tsv"]
    assert "use gear up or gear down" not in tsv
    lua.execute("binding.down = 68")
    assert "ready" in lua.globals().request("1 1234-10000-0 2 11 catalog FA-18C_hornet\n")
    assert (
        "use gear up or gear down" in lua.globals().files["test/dcsctl\\catalog-FA-18C_hornet.tsv"]
    )


@pytest.mark.parametrize(
    "dangerous",
    [
        "Eject",
        "Fuel Shutoff - Left - PULL",
        "Fuel Shut-Off Valve",
        "Fuel Shut Off Switch",
        "Engine Cutoff Release",
        "Engine Cut-Off Lever",
        "Engine Cut Off",
        "Fire Ext Discharge",
        "Emergency Jettison",
    ],
)
def test_destructive_controls_stay_blocked_in_safe_categories(lua: Any, dangerous: str) -> None:
    cockpit_ready(lua, "F-14B", dangerous, 1.0)
    lua.execute(
        "binding.category = 'ACM Panel'; binding.cockpit_device_id = 55; binding.down = 3138"
    )
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog F-14B\n")
    assert "requires cockpit device" in lua.globals().files["test/dcsctl\\catalog-F-14B.tsv"]
    assert "failed" in lua.globals().request("1 1234-10000-0 2 11 bind device\n")


@pytest.mark.parametrize(
    ("aircraft", "category", "allowed"),
    [
        ("F-16C_50", "HOTAS", True),
        ("F-16C_50", "Emergency", False),
        ("F-16C_50", "Cheat", False),
        ("A-4E-C", "Flight Control", True),
        ("A-4E-C", "Debug", False),
        ("A-4E-C", "Unknown Panel", False),
        ("F-22A", "Systems", True),
        ("F-22A", {"Systems", "Emergency"}, False),
        ("F-22A", "Cheat", False),
    ],
)
def test_f16_a4e_f22_safe_categories_and_rejections(
    lua: Any, aircraft: str, category: str | set[str], allowed: bool
) -> None:
    cockpit_ready(lua, aircraft, "Safe Toggle Switch", 1.0)
    if isinstance(category, set):
        cat_expr = "{" + ", ".join(f"'{c}'" for c in sorted(category)) + "}"
    else:
        cat_expr = f"'{category}'"
    lua.execute(
        f"binding.category = {cat_expr}; binding.cockpit_device_id = 12; binding.down = 3005"
    )
    assert "ready" in lua.globals().request(f"1 1234-10000-0 1 10 catalog {aircraft}\n")
    reply = lua.globals().request("1 1234-10000-0 2 11 bind device\n")
    assert ("bind device sent" in reply) is allowed


def test_tactical_falls_back_from_mission_to_server_env(lua: Any) -> None:
    lua.execute("""
      tactical_envs = {}
      net = {
        dostring_in = function(env, _code)
          table.insert(tactical_envs, env)
          if env == 'mission' then return '' end
          return 'AIRBASE\\tBatumi\\t2\\t1000.0\\t10.0\\t2000.0'
        end
      }
      callbacks.onSimulationStart()
    """)
    assert "tactical ready" in lua.globals().request("1 1234-10000-0 1 10 tactical\n")
    envs = [lua.globals().tactical_envs[i] for i in range(1, len(lua.globals().tactical_envs) + 1)]
    assert envs == ["mission", "server"]
    assert "AIRBASE\tBatumi" in lua.globals().files["test/dcsctl\\tactical.tsv"]


@pytest.mark.parametrize(
    "break_release",
    [
        "Export.GetDevice = nil",
        "Export.GetDevice = function() return nil end",
        "Export.GetDevice = function() return { SetCommand = function() error('boom') end } end",
    ],
)
def test_momentary_cockpit_device_release_failure_branches(lua: Any, break_release: str) -> None:
    cockpit_ready(lua, "F-16C_50", "ICP Master Mode Button - A-A", 1.0)
    lua.execute(
        "binding.cockpit_device_id = 17; binding.down = 3001; "
        "binding.up = 3001; binding.value_up = 0.0"
    )
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog F-16C_50\n")
    assert "bind device pending release" in lua.globals().request(
        "1 1234-10000-0 2 11 bind device\n"
    )
    lua.execute(f"{break_release}; now = now + 0.6; callbacks.onSimulationFrame()")
    assert "binding release failed" in lua.globals().files["test/dcsctl\\status.txt"]


def test_radio_queue_appends_consecutive_sequences_without_dropping_steps(lua: Any) -> None:
    lua.execute("""
      paused = false
      sent_cmds = {}
      Export.LoSetCommand = function(id) table.insert(sent_cmds, id) end
      callbacks.onSimulationStart()
    """)
    assert "radio 179,970,966 sent" in lua.globals().request(
        "1 1234-10000-0 1 10 radio 179,970,966\n"
    )
    # Second request arrives before delayed steps fire: must append, NOT overwrite!
    assert "radio 967 sent" in lua.globals().request("1 1234-10000-0 2 11 radio 967\n")
    # Advance frames so all remaining queued steps fire in strict FIFO order
    lua.execute("""
      for _ = 1, 6 do
        now = now + 0.3
        callbacks.onSimulationFrame()
      end
    """)
    got = [lua.globals().sent_cmds[i] for i in range(1, len(lua.globals().sent_cmds) + 1)]
    assert got == [179, 970, 966, 967]

    # Queue overflow guard (> 18 queued steps)
    assert "radio 179,966,967,968,969,970 sent" in lua.globals().request(
        "1 1234-10000-0 3 13 radio 179,966,967,968,969,970\n"
    )
    for seq in (4, 5):
        lua.globals().request(f"1 1234-10000-0 {seq} {10 + seq} radio 179,966,967,968,969,970\n")
    lua.execute("now = now - 0.1")
    assert "rejected: radio queue full" in lua.globals().request(
        "1 1234-10000-0 6 15 radio 179,966,967,968,969,970\n"
    )


def test_tactical_script_emits_coalition_bullseye(lua: Any) -> None:
    lua.execute("""
      net = {
        dostring_in = function(env, code)
          if env ~= 'mission' then return '' end
          local chunk = assert(loadstring(code))
          setfenv(chunk, {
            tostring = tostring,
            type = type,
            pcall = pcall,
            ipairs = ipairs,
            string = string,
            table = table,
            _G = {},
            world = {
              getAirbases = function() return {} end,
              getPlayer = function() return { getCoalition = function() return 2 end } end,
            },
            coalition = {
              getMainRefPoint = function(side)
                assert(side == 2)
                return { x = -319340.8, y = 0, z = 903865.7 }
              end,
              getGroups = function() return {} end,
            },
          })
          return chunk()
        end
      }
      callbacks.onSimulationStart()
    """)
    assert "tactical ready" in lua.globals().request("1 1234-10000-0 1 10 tactical\n")
    tsv = lua.globals().files["test/dcsctl\\tactical.tsv"]
    assert "PLAYER\t2" in tsv
    assert "BULLSEYE\t-319340.8\t903865.7" in tsv


def radio_view_ready(lua: Any) -> None:
    lua.execute("""
      paused = false
      sent_cmds = {}
      Export.LoSetCommand = function(id) table.insert(sent_cmds, id) end
      callbacks.onSimulationStart()
    """)


def sent_commands(lua: Any) -> list[int]:
    cmds = lua.globals().sent_cmds
    return [cmds[i] for i in range(1, len(cmds) + 1)]


def run_frames(lua: Any, count: int = 6) -> None:
    lua.execute(f"for _ = 1, {count} do now = now + 0.3; callbacks.onSimulationFrame() end")


def test_view_sends_allowlisted_desktop_view(lua: Any) -> None:
    radio_view_ready(lua)
    assert "view 7 sent" in lua.globals().request("1 1234-10000-0 1 10 view 7\n")
    assert sent_commands(lua) == [7]


@pytest.mark.parametrize(
    ("arg", "change"),
    [
        ("999", ""),
        ("abc", ""),
        ("7", "multiplayer = true"),
        ("7", "callbacks.onSimulationStop()"),
        ("7", "Export.LoSetCommand = nil"),
    ],
)
def test_view_rejections_send_nothing(lua: Any, arg: str, change: str) -> None:
    radio_view_ready(lua)
    lua.execute(change)
    sess = "1234-10000-1" if "onSimulationStop" in change else "1234-10000-0"
    status = lua.globals().request(f"1 {sess} 1 10 view {arg}\n")
    assert "rejected: view command unavailable" in status
    assert sent_commands(lua) == []


@pytest.mark.parametrize(
    ("arg", "change"),
    [
        ("999", ""),
        ("179,abc", ""),
        ("179,966,967,968,969,970,971", ""),
        ("179", "multiplayer = true"),
        ("179", "paused = true"),
        ("179", "callbacks.onSimulationStop()"),
        ("179", "Export.LoSetCommand = nil"),
    ],
)
def test_radio_rejections_send_and_queue_nothing(lua: Any, arg: str, change: str) -> None:
    radio_view_ready(lua)
    lua.execute(change)
    sess = "1234-10000-1" if "onSimulationStop" in change else "1234-10000-0"
    status = lua.globals().request(f"1 {sess} 1 10 radio {arg}\n")
    assert "rejected: radio command unavailable" in status
    lua.execute("paused = false; multiplayer = false; callbacks.onSimulationStart()")
    run_frames(lua)
    assert sent_commands(lua) == []


def test_radio_single_step_sends_now_and_leaves_no_queue(lua: Any) -> None:
    radio_view_ready(lua)
    assert "radio 179 sent" in lua.globals().request("1 1234-10000-0 1 10 radio 179\n")
    run_frames(lua)
    assert sent_commands(lua) == [179]
    assert "radio 966 sent" in lua.globals().request("1 1234-10000-0 2 12 radio 966\n")
    assert sent_commands(lua) == [179, 966]


@pytest.mark.parametrize(
    "interrupt",
    [
        "Export.LoGetSelfData = function() return {Name='P-51D'} end",
        "paused = true; now = now + 0.3; callbacks.onSimulationFrame(); paused = false",
        "callbacks.onSimulationStop(); now = now + 0.3; callbacks.onSimulationFrame();"
        " callbacks.onSimulationStart()",
    ],
)
def test_radio_queue_abandoned_on_session_change_pause_or_stop(lua: Any, interrupt: str) -> None:
    radio_view_ready(lua)
    assert "radio 179,970,966 sent" in lua.globals().request(
        "1 1234-10000-0 1 10 radio 179,970,966\n"
    )
    assert sent_commands(lua) == [179]
    lua.execute(interrupt)
    run_frames(lua)
    assert sent_commands(lua) == [179]


def test_tactical_survives_dead_static_airbase_and_rejects_lua_error_output(lua: Any) -> None:
    lua.execute("""
      net = {
        dostring_in = function(env, code)
          if env ~= 'mission' then return '' end
          local chunk = assert(loadstring(code))
          setfenv(chunk, {
            tostring = tostring,
            type = type,
            pcall = pcall,
            ipairs = ipairs,
            string = string,
            table = table,
            _G = {},
            world = {
              getAirbases = function()
                return {
                  { getCoalition = function() error("Static doesn't exist") end },
                  {
                    isExist = function() return false end,
                    getCoalition = function() return 2 end,
                    getName = function() return 'DeadFARP' end,
                  },
                  {
                    isExist = function() return true end,
                    getCoalition = function() return 2 end,
                    getName = function() return 'Vaziani' end,
                    getPoint = function() return { x = 100.0, y = 450.0, z = 200.0 } end,
                  },
                }
              end,
              getPlayer = function() return { getCoalition = function() return 2 end } end,
            },
            coalition = { getGroups = function() return {} end },
          })
          return chunk()
        end
      }
      callbacks.onSimulationStart()
    """)
    assert "tactical ready" in lua.globals().request("1 1234-10000-0 1 10 tactical\n")
    tsv = lua.globals().files["test/dcsctl\\tactical.tsv"]
    assert "AIRBASE\tVaziani\t2\t100.0\t450.0\t200.0" in tsv
    assert "DeadFARP" not in tsv
    assert "Static doesn't exist" not in tsv

    # Raw Lua error string returned by dostring_in must be rejected, never saved as tactical ready.
    lua.execute("""
      net.dostring_in = function(_env, _code)
        return "[string \\"x\\"]:40: Static doesn't exist"
      end
    """)
    assert "rejected: tactical failed" in lua.globals().request("1 1234-10000-0 2 11 tactical\n")


def test_flight_exports_snares_payload_and_rwr_threat_cues(lua: Any) -> None:
    lua.execute("""
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoGetSnares = function() return { chaff = 60, flare = 30 } end
      Export.LoGetPayloadInfo = function()
        return {
          Cannon = { shells = 510 },
          Stations = {
            [1] = {
              count = 2, CLSID = 'AIM-9X',
              weapon = { level1 = 4, level2 = 4, level3 = 7, level4 = 1 },
            },
            [2] = {
              count = 0, CLSID = 'EMPTY',
              weapon = { level1 = 4, level2 = 4, level3 = 7, level4 = 2 },
            },
          },
        }
      end
      Export.LoGetNameByType = function(_l1, _l2, _l3, _l4) return 'AIM-9X' end
      Export.LoGetTWSInfo = function()
        return {
          Emitters = {
            { SignalType = 'scan', Azimuth = 0.5, Priority = 10 },
            { SignalType = 'missile_radio_guided', Azimuth = 1.5707963, Priority = 180 },
          },
        }
      end
      callbacks.onSimulationStart()
    """)
    status = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.snares.chaff=60" in status
    assert "flight.snares.flare=30" in status
    assert "flight.payload.gun_rounds=510" in status
    assert "flight.payload.missiles=2" in status
    assert "flight.payload.stores=2xAIM-9X" in status
    assert "flight.threat.emitters=2" in status
    assert "flight.threat.radar_lock=true" in status
    assert "flight.threat.missile_launch=true" in status
    assert "flight.threat.bearing_deg=90.0" in status
    assert "flight.threat.bearing_frame=relative" in status


def test_spawn_falls_through_from_mission_env_to_server_and_uses_client_players(
    lua: Any,
) -> None:
    lua.execute("""
      local calls = {}
      net = {
        dostring_in = function(env, code)
          calls[#calls + 1] = env
          local chunk = assert(loadstring(code))
          if env == "mission" then
            setfenv(chunk, {
              math=math, string=string, tostring=tostring, pairs=pairs, ipairs=ipairs,
              pcall=pcall, type=type, _G={},
            })
            return chunk()
          end
          local added = nil
          local player = {
            isExist = function() return true end,
            getPosition = function() return { p={x=0,y=3000,z=0}, x={x=1,y=0,z=0} } end,
            getVelocity = function() return { x=200, y=0, z=0 } end,
            getCoalition = function() return 2 end,
          }
          setfenv(chunk, {
            math=math, string=string, tostring=tostring, pairs=pairs, ipairs=ipairs,
            pcall=pcall, type=type, _G={},
            world = { getPlayer = function() return nil end },
            land = { getHeight = function() return 100 end },
            country = { id = { RUSSIA = 0, USA = 2 } },
            Group = {
              Category = { AIRPLANE = 0 },
              getByName = function(n)
                return added == n and {
                  getSize = function() return 1 end,
                  getController = function() return nil end,
                } or nil
              end,
            },
            coalition = {
              getPlayers = function(s) return s == 2 and { player } or {} end,
              getCountryCoalition = function(id) return id == 0 and 1 or 2 end,
              addGroup = function(_cid, _cat, spec) added = spec.name end,
            },
          })
          return chunk()
        end,
      }
      _G.spawn_calls = calls
      callbacks.onSimulationStart()
    """)
    status = lua.globals().request("1 1234-10000-0 1 10 spawn F-4E,hostile,3704\n")
    assert lua.globals().spawn_calls[1] == "mission"
    assert lua.globals().spawn_calls[2] == "server"
    assert "last=spawned Joker-F-4E-1" in status


def test_staged_load_mission_allowlist_and_guards(lua: Any) -> None:
    lua.execute("""
      loaded = {}
      staged = { ['test/dcsctl\\\\stage\\\\active.miz'] = 'file' }
      lfs.attributes = function(p, attr) return attr == 'mode' and staged[p] or nil end
      net = {
        dostring_in = function(env, code)
          table.insert(loaded, env .. ':' .. code)
          return ''
        end,
        load_mission = function(p) table.insert(loaded, 'net:' .. p) end,
      }
      callbacks.onSimulationStart()
    """)
    st = lua.globals().request("1 1234-10000-0 1 10 load active\n")
    assert "load active accepted" in st
    assert "a_load_mission(" in lua.globals().loaded[1]
    assert "active.miz" in lua.globals().loaded[1]
    assert "rejected: load unavailable" in lua.globals().request(
        "1 1234-10000-0 2 11 load missing\n"
    )
    assert "rejected" in lua.globals().request("1 1234-10000-0 3 12 load ../escape\n")
    lua.globals().multiplayer = True
    assert "rejected: load unavailable" in lua.globals().request(
        "1 1234-10000-0 4 13 load active\n"
    )
    assert len(lua.globals().loaded) == 1
    # When net.dostring_in returns (err, false), hook falls back to net.load_mission
    lua.globals().multiplayer = False
    lua.execute("""
      net.dostring_in = function() return 'no mission env', false end
    """)
    assert "load active accepted" in lua.globals().request("1 1234-10000-0 5 14 load active\n")
    assert lua.globals().loaded[2].startswith("net:")


def test_flight_exports_mach_accel_and_eject_pulses_three_times(lua: Any) -> None:
    native_ready(lua)
    lua.execute("""
      Export.LoGetMachNumber = function() return 0.87 end
      Export.LoGetAccelerationUnits = function() return { x = 0.2, y = 4.5, z = -0.1 } end
      package.loaded['Input.Data'].getProfileKeyCommands = function() return {
        {hash='d83', name='Eject (3 times)', category='Systems', down=83}
      } end
      callbacks.onSimulationStart()
    """)
    status = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.mach=0.87" in status
    assert "flight.accel.y=4.5" in status

    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    reply = lua.globals().request("1 1234-10000-0 2 11 bind d83\n")
    assert "sent (3x eject)" in reply
    assert len(lua.globals().commands) == 1
    assert lua.globals().commands[1] == 83
    lua.execute("now = now + 0.15; callbacks.onSimulationFrame()")
    lua.execute("now = now + 0.15; callbacks.onSimulationFrame()")
    got = [lua.globals().commands[i] for i in range(1, len(lua.globals().commands) + 1)]
    assert got == [83, 83, 83]
    # Extra frame does not send a fourth pulse.
    lua.execute("now = now + 0.5; callbacks.onSimulationFrame()")
    assert len(lua.globals().commands) == 3

    # Session switch mid-eject clears remaining pulses.
    lua.globals().request("1 1234-10000-0 3 13 bind d83\n")
    assert len(lua.globals().commands) == 4
    lua.globals().callbacks.onMissionLoadBegin()
    lua.execute("now = now + 0.5; callbacks.onSimulationFrame()")
    assert len(lua.globals().commands) == 4


def test_nearest_carrier_relative_telemetry_and_guards(lua: Any) -> None:
    lua.execute("""
      paused = false
      obj_allowed = true
      carrier_x = 1000.0
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoIsObjectExportAllowed = function() return obj_allowed end
      Export.LoGetSelfData = function()
        return {
          Name = 'FA-18C_hornet',
          CoalitionID = 2,
          Position = { x = carrier_x + 25.0, y = 20.4, z = 500.0 - 8.0 },
        }
      end
      Export.LoGetPlayerPlaneId = function() return 100 end
      Export.LoGetWorldObjects = function()
        return {
          [100] = {
            Name = 'FA-18C_hornet', UnitName = 'CVN-74 Hornet-1', CoalitionID = 2,
            Type = { level1 = 1, level2 = 1, level3 = 1 },
            Position = { x = carrier_x + 25.0, y = 20.4, z = 500.0 - 8.0 },
            Heading = 0.0,
          },
          [101] = {
            Name = 'FA-18C_hornet', UnitName = 'Stennis CAP 1', CoalitionID = 2,
            Type = { level1 = 1, level2 = 1, level3 = 1 },
            Position = { x = carrier_x + 24.0, y = 20.4, z = 500.0 - 8.0 },
            Heading = 0.0,
          },
          [102] = {
            Name = 'USS_Arleigh_Burke_IIa', UnitName = 'CVN Escort 1', CoalitionID = 2,
            Type = { level1 = 3, level2 = 12, level3 = 14 },
            Position = { x = carrier_x + 24.0, y = 0.0, z = 500.0 - 8.0 },
            Heading = 0.0,
          },
          [103] = {
            Name = 'FA-18C_hornet', UnitName = 'CVN-74 Fake', CoalitionID = 2,
            Position = { x = carrier_x + 24.5, y = 20.4, z = 500.0 - 8.0 },
            Heading = 0.0,
          },
          [1] = {
            Name = 'KUZNECOW', UnitName = 'Red Carrier', CoalitionID = 1,
            Type = { level1 = 3, level2 = 12, level3 = 12 },
            Position = { x = carrier_x + 5.0, y = 0.0, z = 500.0 },
            Heading = 0.0,
          },
          [2] = {
            Name = 'USS_Arleigh_Burke_IIa', UnitName = 'Escort Destroyer', CoalitionID = 2,
            Type = { level1 = 3, level2 = 12, level3 = 14 },
            Position = { x = carrier_x + 2.0, y = 0.0, z = 500.0 },
            Heading = 0.0,
          },
          [3] = {
            Name = 'Stennis', UnitName = 'Unknown Side Carrier',
            Type = { level1 = 3, level2 = 12, level3 = 12 },
            Position = { x = carrier_x + 1.0, y = 0.0, z = 500.0 },
            Heading = 0.0,
          },
          [4] = {
            Name = 'Stennis', UnitName = 'CVN-74 Stennis', CoalitionID = 2,
            Type = { level1 = 3, level2 = 12, level3 = 12 },
            Position = { x = carrier_x, y = 0.0, z = 500.0 },
            Heading = 0.0,
          },
          [5] = {
            Name = 'Stennis', UnitName = 'Far Carrier', CoalitionID = 2,
            Type = { level1 = 3, level2 = 12, level3 = 12 },
            Position = { x = carrier_x + 5000.0, y = 0.0, z = 500.0 },
            Heading = 0.0,
          },
        }
      end
      callbacks.onSimulationStart()
    """)
    st1 = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.carrier.name=CVN-74 Stennis" in st1
    assert "flight.carrier.type=Stennis" in st1
    assert "flight.carrier.rel_fwd_m=25" in st1
    assert "flight.carrier.rel_right_m=-8" in st1
    assert "flight.carrier.rel_alt_m=20.4" in st1
    assert "flight.carrier.heading_deg=0" in st1
    assert "Red Carrier" not in st1
    assert "Escort Destroyer" not in st1
    assert "Unknown Side Carrier" not in st1
    assert "CVN-74 Hornet-1" not in st1
    assert "Stennis CAP 1" not in st1
    assert "CVN Escort 1" not in st1
    assert "CVN-74 Fake" not in st1

    # Advance 1 second with carrier moving +12.85 m/s North -> finite-diff speed exported.
    lua.execute("carrier_x = carrier_x + 12.85; now = now + 1.0; callbacks.onSimulationFrame()")
    st2 = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.carrier.speed_mps=12.85" in st2

    # When LoIsObjectExportAllowed returns false, carrier telemetry is omitted cleanly.
    lua.execute("obj_allowed = false; now = now + 1.0; callbacks.onSimulationFrame()")
    st3 = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.carrier.name=" not in st3


def test_hornet_gun_trigger_holds_for_missile_launch_delay(lua: Any) -> None:
    cockpit_ready(lua, "FA-18C_hornet", "Gun Trigger - SECOND DETENT (Press to shoot)", 1.0)
    lua.execute(
        "binding.category = 'Stick'; binding.cockpit_device_id = 13; binding.down = 3002; "
        "binding.up = 3002; binding.value_up = 0.0"
    )
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog FA-18C_hornet\n")
    assert "bind device pending release" in lua.globals().request(
        "1 1234-10000-0 2 11 bind device\n"
    )
    assert len(lua.globals().device_calls) == 1
    # At +0.5 s trigger is STILL held (1.15 s dwell for AIM-7/AIM-120 launch delay)
    lua.execute("now = now + 0.5; callbacks.onSimulationFrame()")
    assert len(lua.globals().device_calls) == 1
    # At +1.2 s total trigger releases cleanly
    lua.execute("now = now + 0.7; callbacks.onSimulationFrame()")
    assert len(lua.globals().device_calls) == 2
    assert lua.globals().device_calls[2][3] == 0.0
    assert "sent and released" in lua.globals().files["test/dcsctl\\status.txt"]


def test_concurrent_bindings_and_incoming_missile_export(lua: Any) -> None:
    cockpit_ready(lua, "FA-18C_hornet", "Dispense Switch - Forward(CHAFF)/Center(OFF)", 1.0)
    lua.execute("""
      local b1 = {
        hash='trig', name='Gun Trigger - SECOND DETENT (Press to shoot)',
        category='Stick', cockpit_device_id=13, down=3002, value_down=1.0, up=3002, value_up=0.0
      }
      local b2 = {
        hash='aacq', name='Sensor Control Switch - Right',
        category='HOTAS', cockpit_device_id=13, down=3008, value_down=1.0, up=3008, value_up=0.0
      }
      package.loaded['Input.Data'].getProfileKeyCommands = function() return {b1, b2} end
      Export.LoGetSelfData = function()
        return { Name='FA-18C_hornet', CoalitionID=2, Heading=0.0, Position={x=0, y=3000, z=0} }
      end
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoIsObjectExportAllowed = function() return true end
      msl_x = 8000.0
      Export.LoGetWorldObjects = function()
        return {
          [101] = {
            Name='SA3M9M', CoalitionID=1,
            Type={level1=4, level2=4, level3=34, level4=1},
            Position={x=msl_x, y=3000, z=8000.0}
          },
          [102] = {
            Name='AIM_7', CoalitionID=2,
            Type={level1=4, level2=4, level3=7, level4=1},
            Position={x=2000, y=3000, z=0}
          },
        }
      end
    """)
    assert "ready" in lua.globals().request("1 1234-10000-0 1 10 catalog FA-18C_hornet\n")
    # Concurrent bindings: aacq fires while 1.15s trigger hold is still pending release!
    assert "bind trig pending release" in lua.globals().request("1 1234-10000-0 2 11 bind trig\n")
    assert "bind aacq pending release" in lua.globals().request("1 1234-10000-0 3 11 bind aacq\n")
    assert len(lua.globals().device_calls) == 2
    lua.execute("now = now + 0.3; callbacks.onSimulationFrame()")
    assert len(lua.globals().device_calls) == 4

    # Closing hostile SA3M9M exports missile_launch=true, relative bearing (~45 deg), range & type
    lua.execute("msl_x = 7000.0; now = now + 0.6; callbacks.onSimulationFrame()")
    st = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.threat.missile_launch=true" in st
    assert "flight.threat.missile_type=SA3M9M" in st
    assert "flight.threat.bearing_frame=relative" in st
    assert "flight.threat.missile_range_nm=" in st


def test_hook_fps_optimizations_and_mission_waypoint_export(lua: Any) -> None:
    lua.execute("""
      world_calls = 0
      self_calls = 0
      Export.LoGetSelfData = function()
        self_calls = self_calls + 1
        return { Name='F-14BU', CoalitionID=2, Heading=0.0, Position={x=0, y=5000, z=0} }
      end
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoIsObjectExportAllowed = function() return true end
      Export.LoGetWorldObjects = function()
        world_calls = world_calls + 1
        return {
          [201] = {
            Name='CVN-74 Stennis', CoalitionID=2,
            Type={level1=3, level2=12, level3=12, level4=1},
            Position={x=50, y=0, z=0}, Heading=0.0
          }
        }
      end
      net = {
        dostring_in = function(env, code)
          if code:find('WAYPOINT') then
            return (
              'PLAYER\\t2\\tPlayer - F-14\\n'
              .. 'WAYPOINT\\tWP1\\t10000.0\\t6000.0\\t20000.0\\n'
              .. 'WAYPOINT\\tIP\\t84721.0\\t6000.0\\t94261.0\\n'
              .. 'WAYPOINT\\tST\\t98000.0\\t120.0\\t105000.0'
            )
          end
          return ''
        end
      }
      callbacks.onSimulationStart()
      callbacks.onSimulationFrame()
      -- 10 high-FPS frames within 0.1s after initial tick must invoke LoGetSelfData ZERO times
      self_calls = 0
      for i = 1, 10 do
        now = now + 0.01
        callbacks.onSimulationFrame()
      end
    """)
    assert lua.globals().self_calls == 0
    # One 0.5s telemetry tick calls LoGetWorldObjects ONCE (shared by carrier + missile scan)
    lua.execute("world_calls = 0; now = now + 0.6; callbacks.onSimulationFrame()")
    assert lua.globals().world_calls == 1
    assert "tactical ready" in lua.globals().request("1 1234-10000-0 1 11 tactical\n")
    tsv = lua.globals().files["test/dcsctl\\tactical.tsv"]
    assert "PLAYER\t2\tPlayer - F-14" in tsv
    assert "WAYPOINT\tIP\t84721.0\t6000.0\t94261.0" in tsv
    assert "WAYPOINT\tST\t98000.0\t120.0\t105000.0" in tsv


def test_round5_lua_ir_missile_no_radar_lock_and_client_group_waypoints(lua: Any) -> None:
    lua.execute("""
      paused = false
      msl_x = 12000.0
      Export.LoGetSelfData = function()
        return { Name='FA-18C_hornet', CoalitionID=2, Heading=0.0, Position={x=0, y=5000, z=0} }
      end
      Export.LoGetTWSInfo = function() return { Emitters = {} } end
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoIsObjectExportAllowed = function() return true end
      Export.LoGetWorldObjects = function()
        return {
          [901] = {
            Name='R-73', CoalitionID=1,
            Type={level1=4, level2=4, level3=7, level4=1},
            Position={x=msl_x, y=5000, z=0}
          }
        }
      end
      callbacks.onSimulationStart()
      callbacks.onSimulationFrame()
      msl_x = 11500.0; now = now + 0.6; callbacks.onSimulationFrame()
    """)
    st = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.threat.missile_launch=true" in st
    assert "flight.threat.missile_type=R-73" in st
    assert "flight.threat.radar_lock=false" in st

    # Verify mission Lua snippet prefers exact Client group over an unrelated Player-skill group
    lua.execute("""
      captured_mission_code = nil
      net = {
        dostring_in = function(env, code)
          if code:find('WAYPOINT') then captured_mission_code = code end
          return ''
        end
      }
      request('1 1234-10000-0 9 11 tactical\\n')
    """)
    code = lua.globals().captured_mission_code
    assert isinstance(code, str)
    lua.execute("""
      env = {
        mission = {
          coalition = {
            blue = {
              country = {
                [1] = {
                  plane = {
                    group = {
                      [1] = {
                        name = 'Viper-1',
                        units = { [1] = { name = 'Viper-1-1', skill = 'Player' } },
                        route = {
                          points = { [1] = { name = 'VIPER_WRONG_WP', x = 1, alt = 0, y = 1 } }
                        }
                      },
                      [2] = {
                        name = 'Hornet-2',
                        units = { [1] = { name = 'Hornet-2-1', skill = 'Client' } },
                        route = {
                          points = {
                            [1] = { name = 'HORNET_RIGHT_WP', x = 100, alt = 500, y = 200 }
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
      world = {
        getPlayer = function()
          return {
            getCoalition = function() return 2 end,
            getName = function() return 'Hornet-2-1' end,
            getGroup = function() return { getName = function() return 'Hornet-2' end } end,
            getController = function() return nil end
          }
        end,
        getAirbases = function() return {} end
      }
      coalition = {}
    """)
    out = lua.eval(f"(function()\n{code}\nend)()")
    assert "WAYPOINT\tHORNET_RIGHT_WP\t100.0\t500.0\t200.0" in out
    assert "VIPER_WRONG_WP" not in out
