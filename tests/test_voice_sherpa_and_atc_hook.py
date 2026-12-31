# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for DCS hook extensions, SRS telemetry listener, and Sherpa-ONNX / zero-regex voice."""

from __future__ import annotations

import importlib
import importlib.util
import json
import math
import socket
import struct
import sys
import types
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import srs_telemetry
from dcsctl.adapters.srs_telemetry import (
    SrsIffState,
    SrsRadioChannel,
    SrsRadioSnapshot,
    SrsTelemetryListener,
    format_srs_summary,
    parse_srs_payload,
)
from dcsctl.adapters.voice import (
    AlwaysOpenRingCapture,
    FasterWhisperTranscriber,
    SherpaOnnxTranscriber,
    compute_rms_profile,
    create_transcriber,
    normalize_float32_to_pcm16,
)
from dcsctl.core.errors import DcsctlError
from dcsctl.core.voice import (
    FRAME_SAMPLES,
    MAX_RECORD_BYTES,
    SAMPLE_RATE_HZ,
    STT_BACKENDS,
    VOICE_MODELS,
    build_live_hotwords,
    clean_transcript,
    is_steady_noise_filler,
    match_wake_word,
)

HOOK_PATH = Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua"


@pytest.fixture
def hook_lua() -> Any:
    runtime = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    runtime.execute(r"""
      files = {}; now = 10.0; model_t = 100.0; multiplayer = false; paused = false
      theatre_calls = 0
      os.time = function() return 1234 end
      os.remove = function(path) files[path] = nil; return true end
      os.rename = function(a, b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {
        writedir = function() return 'test/' end,
        mkdir = function() end,
        attributes = function(p, attr) return attr == 'mode' and files[p] and 'file' or nil end,
      }
      io.open = function(path, mode)
        if mode == 'r' and not files[path] then return nil end
        if mode == 'w' or mode == 'wb' then files[path] = '' end
        return {
          read = function(self, n) return files[path]:sub(1, n) end,
          write = function(self, ...)
            for _, v in ipairs({...}) do files[path] = files[path] .. tostring(v) end
          end,
          close = function() end,
        }
      end
      Sim = {
        getRealTime = function() return now end,
        getModelTime = function() return model_t end,
        getPause = function() return paused end,
        setPause = function(value) paused = value end,
        isMultiplayer = function() return multiplayer end,
        exitProcess = function() end,
        makeScreenShot = function() end,
        getMissionName = function() return 'Voice & Gaze Test' end,
        setUserCallbacks = function(value) callbacks = value end,
        getTheatreID = function() theatre_calls = theatre_calls + 1; error('must not call') end,
      }
      DCS = Sim
      Export = {
        LoIsOwnshipExportAllowed = function() return true end,
        LoIsObjectExportAllowed = function() return true end,
        LoGetSelfData = function()
          return {
            Name = 'FA-18C_hornet',
            CoalitionID = 2,
            Position = { x = 0.0, y = 1000.0, z = 0.0 },
            Heading = 0.5,
            Pitch = 0.05,
            Bank = -0.1,
          }
        end,
      }
    """)
    runtime.execute(HOOK_PATH.read_text(encoding="utf-8"))
    return runtime


# ---------------------------------------------------------------------------
# 1. DCS Hook: 60 Hz UDP Camera Emitter, Menu Visibility & FOV
# ---------------------------------------------------------------------------


def test_hook_camera_udp_graceful_noop_without_socket(hook_lua: Any) -> None:
    hook_lua.execute("""
      package.loaded['socket'] = nil
      package.preload['socket'] = function() error('socket unavailable') end
      Export.LoGetCameraPosition = function()
        return {
          p = {x = 1, y = 2, z = 3},
          x = {x = 1, y = 0, z = 0},
          y = {x = 0, y = 1, z = 0},
          z = {x = 0, y = 0, z = 1},
        }
      end
      callbacks.onSimulationStart()
      now = now + 0.05
      callbacks.onSimulationFrame()
    """)
    status = hook_lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.cam.px=1.000" in status
    assert "flight.cam.menu_open=false" in status


def test_hook_camera_udp_60hz_contract_menu_and_fov(hook_lua: Any) -> None:
    hook_lua.execute("""
      udp_packets = {}
      fov_mode = 'valid'
      package.loaded['socket'] = {
        udp = function()
          return {
            settimeout = function() end,
            sendto = function(_self, data, host, port)
              table.insert(udp_packets, {data = data, host = host, port = port})
            end,
          }
        end,
      }
      Export.LoGetCameraPosition = function()
        return {
          p = {x = 10.5, y = 1002.25, z = -4.0},
          x = {x = 1.0, y = 0.0, z = 0.0},
          y = {x = 0.0, y = 1.0, z = 0.0},
          z = {x = 0.0, y = 0.0, z = 1.0},
        }
      end
      Export.LoCreateCameraRequest = function()
        if fov_mode == 'valid' then return { fov = 65.5 } end
        if fov_mode == 'neg' then return { fov = -1.0 } end
        error('not enabled')
      end
      callbacks.onSimulationStart()
      -- First frame emits immediately.
      now = 10.020
      callbacks.onSimulationFrame()
      -- Rapid frame (< 0.016s) is throttled.
      now = 10.028
      callbacks.onSimulationFrame()
      -- Next >= 0.016s frame emits again with custom port and menu open.
      _G.dcsctl_camera_udp_port = 17965
      callbacks.onShowGameMenu(true)
      fov_mode = 'neg'
      now = 10.040
      callbacks.onSimulationFrame()
      -- Briefing / Pool / Resume / GameMenu(false) transitions + FOV error fallback.
      callbacks.onShowBriefing()
      callbacks.onSimulationResume()
      callbacks.onShowPool()
      callbacks.onShowGameMenu(false)
      fov_mode = 'err'
      _G.dcsctl_camera_udp_port = 'invalid'
      now = 10.060
      callbacks.onSimulationFrame()
      -- Ownship export disallowed blocks emission.
      Export.LoIsOwnshipExportAllowed = function() return false end
      now = 10.080
      callbacks.onSimulationFrame()
    """)
    pkts = hook_lua.globals().udp_packets
    assert len(pkts) == 8

    p1 = pkts[1]
    assert p1.host == "127.0.0.1"
    assert p1.port == 17960
    assert len(p1.data) <= 512
    assert "\n" not in p1.data
    obj1 = json.loads(p1.data)
    assert set(obj1.keys()) == {
        "px",
        "py",
        "pz",
        "xx",
        "xy",
        "xz",
        "yx",
        "yy",
        "yz",
        "zx",
        "zy",
        "zz",
        "sx",
        "sy",
        "sz",
        "hdg",
        "pitch",
        "bank",
        "phase",
        "menu",
        "fov",
        "t",
    }
    assert obj1["px"] == pytest.approx(10.5)
    assert obj1["sx"] == pytest.approx(0.0)
    assert obj1["phase"] == "simulation"
    assert obj1["menu"] is False
    assert obj1["fov"] == pytest.approx(65.5)

    p2 = pkts[2]
    assert p2.port == 17965
    obj2 = json.loads(p2.data)
    assert obj2["menu"] is True

    p3 = pkts[3]
    assert p3.port == 17965
    obj3 = json.loads(p3.data)
    assert obj3["menu"] is True
    assert obj3["fov"] is None

    p_last = pkts[len(pkts)]
    assert p_last.port == 17960
    obj_last = json.loads(p_last.data)
    assert obj_last["menu"] is False
    assert obj_last["fov"] is None
    assert hook_lua.globals().theatre_calls == 0


# ---------------------------------------------------------------------------
# 2. DCS Hook: Early Camera + Top-3 World Gaze, Radios, Radio Messages, Weather
# ---------------------------------------------------------------------------


def test_hook_early_camera_gaze_radios_messages_and_weather_before_cap(hook_lua: Any) -> None:
    hook_lua.execute("""
      Export.LoGetPlayerPlaneId = function() return 10 end
      Export.LoGetCameraPosition = function()
        return {
          p = {x = 0.0, y = 1000.0, z = 0.0},
          x = {x = 1.0, y = 0.0, z = 0.0},
          y = {x = 0.0, y = 1.0, z = 0.0},
          z = {x = 0.0, y = 0.0, z = 1.0},
        }
      end
      Export.LoGetWorldObjects = function()
        return {
          [10] = {
            Name = 'FA-18C_hornet', UnitName = 'Ownship', CoalitionID = 2,
            Type = {level1 = 1, level2 = 1, level3 = 1},
            Position = {x = 0.0, y = 1000.0, z = 0.0}, Speed = 200.0,
          },
          [11] = {
            Name = 'MiG-29A', UnitName = 'Bandit|Alpha', CoalitionID = 1,
            Type = {level1 = 1, level2 = 1, level3 = 1},
            Position = {x = 10000.0, y = 1000.0, z = 200.0}, Speed = 250.0,
          },
          [12] = {
            Name = 'Stennis', UnitName = 'CVN-74 Stennis', CoalitionID = 2,
            Type = {level1 = 3, level2 = 12, level3 = 12},
            Position = {x = 18520.0, y = 0.0, z = 1500.0}, Speed = 10.0,
          },
          [13] = {
            Name = 'SA-10', UnitName = 'SAM Site', CoalitionID = 1,
            Type = {level1 = 2, level2 = 16, level3 = 102},
            Position = {x = 9000.0, y = 50.0, z = 1200.0}, Speed = 0.0,
          },
          [14] = {
            Name = 'AIM-120C', UnitName = 'Missile', CoalitionID = 2,
            Type = {level1 = 4, level2 = 4, level3 = 7},
            Position = {x = 5000.0, y = 1000.0, z = 0.0}, Speed = 900.0,
          },
          [15] = {
            Name = 'Su-27', UnitName = 'OffAxisBandit', CoalitionID = 1,
            Type = {level1 = 1, level2 = 1, level3 = 1},
            Position = {x = 1000.0, y = 1000.0, z = 10000.0}, Speed = 250.0,
          },
        }
      end
      package.loaded['terrain'] = {
        GetHeight = function() return 10.0 end,
        GetTerrainConfig = function(key)
          if key == 'Airdromes' then
            return {
              [1] = {
                id = 1, names = {en = 'Batumi'},
                reference_point = {x = 25000.0, y = 500.0},
                roadnet = 'batumi_rn',
              },
            }
          end
          return {}
        end,
        getRunwayList = function()
          local list = {
            [1] = {
              edge1name = '13', edge2name = '31',
              edge1x = 0.0, edge1y = 0.0, edge2x = -1000.0, edge2y = 1000.0,
            },
          }
          -- Inflate route/airfield lines to force 400-line truncation AFTER early exports!
          for i = 2, 120 do
            list[i] = { edge1x = i, edge1y = i, edge2x = i + 1, edge2y = i + 1 }
          end
          return list
        end,
      }
      Export.GetDevice = function(id)
        if id == 38 then
          return {
            is_on = function() return true end,
            get_frequency = function() return 251000000 end,
            get_modulation = function() return 0 end,
          }
        elseif id == 39 then
          return {
            is_on = function() return true end,
            get_frequency = function() return 131.5 end,
            get_modulation = function() return 1 end,
          }
        elseif id == 40 then
          return {
            is_on = function() return false end,
            get_frequency = function() return 121500000 end,
          }
        elseif id == 41 then
          error('bad device')
        end
        return nil
      end
      Export.LoGetBasicAtmospherePressure = function() return 760.0 end
      -- Wind blowing towards East (+z = 10 m/s) comes FROM West (270 deg) at ~19.4 kt.
      Export.LoGetWindAtPoint = function(_x, _y, _z, _rad) return 0.0, 0.0, 10.0, 1000.0 end

      callbacks.onSimulationStart()
      for i = 1, 10 do
        model_t = 100.0 + i
        callbacks.onRadioMessage('ATC call ' .. tostring(i), 5, true, 5)
      end
      model_t = 111.0
      callbacks.onTriggerMessage('Mission Trigger Warning', 5, false)
      model_t = 112.0
      callbacks.onChatMessage('Wingman: Tally two', 2)
      -- Blank message must be ignored.
      callbacks.onRadioMessage('   ', 5, nil, 0)

      now = now + 0.5
      callbacks.onSimulationFrame()
    """)
    status = hook_lua.globals().files["test/dcsctl\\status.txt"]
    # Truncation was triggered by the huge runway list, yet ALL early telemetry survived!
    assert "flight.truncated=true" in status
    assert "flight.cam.px=0.000" in status
    assert "flight.cam.menu_open=false" in status
    assert status.index("flight.cam.px=") < status.index("flight.nearest_airfield.")

    # Top-3 world gaze sorted by look_deg; Bandit|Alpha (pipe sanitized!), Batumi airfield, CVN-74
    assert "flight.gaze.world.1=Bandit Alpha|MiG-29A|air|hostile|5.4|1.1|3281|486" in status
    assert "flight.gaze.world.2=Batumi|Airdrome|airfield|neutral|" in status
    assert "flight.gaze.world.3=CVN-74 Stennis|Stennis|ship|friendly|" in status
    assert "flight.gaze.world.4=" not in status
    assert "OffAxisBandit" not in status
    assert "AIM-120C" not in status

    # End-to-end Lua -> Python world_state parser contract check
    from dcsctl.adapters import world_state as _ws  # noqa: PLC0415

    parsed_status = dict(ln.split("=", 1) for ln in status.splitlines() if "=" in ln)
    gaze_parsed = _ws._parse_dcs_world_gaze(parsed_status)
    assert len(gaze_parsed) == 3
    assert gaze_parsed[0].coalition == "hostile"
    assert gaze_parsed[0].category == "air"
    assert gaze_parsed[1].category == "airfield"
    assert gaze_parsed[2].coalition == "friendly"
    assert gaze_parsed[2].category == "ship"
    wx_parsed = _ws._parse_dcs_weather(parsed_status)
    assert "RWY 31 (315)" in wx_parsed

    # Dynamic cockpit radios (powered-on first, then off)
    assert "flight.radios.1=38|251.000|AM|true" in status
    assert "flight.radios.2=39|131.500|FM|true" in status
    assert "flight.radios.3=40|121.500|AM|false" in status

    # Weather: 760 mmHg -> 29.92 inHg / 1013.3 hPa; wind 270/19.4 kt -> headwind RWY 31 (315 deg)
    assert "flight.weather.qnh_inhg=29.92" in status
    assert "flight.weather.qnh_hpa=1013.3" in status
    assert "flight.weather.wind_dir_deg=270" in status
    assert "flight.weather.wind_kt=19.4" in status
    assert "flight.weather.runway_hdg_deg=315" in status
    assert "flight.weather.runway_name=31" in status

    # Top-3 most recent messages in status.txt (newest first)
    assert "flight.radio_msg.1=112.0|chat|Wingman: Tally two" in status
    assert "flight.radio_msg.2=111.0|trigger|Mission Trigger Warning" in status
    assert "flight.radio_msg.3=110.0|radio|ATC call 10" in status

    # Bounded 8-entry rolling buffer in radio-messages.tsv (evicted calls 1..4)
    tsv = hook_lua.globals().files["test/dcsctl\\radio-messages.tsv"]
    rows = [line for line in tsv.strip().splitlines() if line]
    assert len(rows) == 9  # header + 8 messages
    assert "ATC call 4" not in tsv
    assert "ATC call 5" in tsv
    assert "112.0\tchat\tWingman: Tally two" in tsv
    assert hook_lua.globals().theatre_calls == 0


def test_hook_weather_calm_wind_table_return_and_subtitle_fallback(hook_lua: Any) -> None:
    hook_lua.execute("""
      Export.LoGetWindAtPoint = function() return { x = 0.0, y = 0.0, z = 0.0 } end
      callbacks.onSimulationStart()
      model_t = 55.0
      callbacks.onRadioMessage('', 5, 'Overlord: Picture clean', 5)
      now = now + 0.5
      callbacks.onSimulationFrame()
    """)
    status = hook_lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.weather.wind_dir_deg=0" in status
    assert "flight.weather.wind_kt=0.0" in status
    assert "flight.radio_msg.1=55.0|radio|Overlord: Picture clean" in status


# ---------------------------------------------------------------------------
# 3. Optional Read-Only SRS UDP Telemetry Listener (100% branch coverage)
# ---------------------------------------------------------------------------


class _FakeUdpSocket:
    def __init__(
        self,
        packets: list[bytes | Exception] | None = None,
        *,
        fail_bind: bool = False,
    ) -> None:
        self.packets: list[bytes | Exception] = list(packets or [])
        self.fail_bind = fail_bind
        self.bound: tuple[str, int] | None = None
        self.blocking: bool | None = None
        self.opts: list[tuple[int, int, int]] = []
        self.closed = False

    def setsockopt(self, level: int, optname: int, value: int) -> None:
        self.opts.append((level, optname, value))

    def setblocking(self, flag: bool) -> None:
        self.blocking = flag

    def bind(self, address: tuple[str, int]) -> None:
        if self.fail_bind:
            raise OSError("address in use")
        self.bound = address

    def recvfrom(self, _bufsize: int) -> tuple[bytes, Any]:
        if not self.packets:
            raise BlockingIOError
        item = self.packets.pop(0)
        if isinstance(item, Exception):
            raise item
        return item, ("127.0.0.1", 50000)

    def close(self) -> None:
        self.closed = True


def test_parse_srs_payload_all_branches() -> None:
    assert parse_srs_payload(b"{bad json") is None
    assert parse_srs_payload("[1, 2, 3]") is None

    payload = {
        "radioInfo": {
            "unit": " FA-18C_hornet ",
            "coalition": 2,
            "selected": 1,
            "ptt": True,
            "radios": [
                "not-a-dict",
                {"name": "", "freq": 0, "modulation": 0},
                {"name": "Intercom", "freq": 0, "modulation": 2},
                {
                    "name": "ARC-210 Comm 1",
                    "freq": 251_000_000.0,
                    "secFreq": 243_000_000.0,
                    "modulation": 0,
                    "enc": True,
                },
                {
                    "name": 123,
                    "freq": 131.5,
                    "secFreq": float("nan"),
                    "modulation": "fm",
                    "enc": False,
                },
                {
                    "name": "BadFreq",
                    "freq": True,
                    "modulation": None,
                },
            ],
            "iff": {
                "mode1": 51,
                "mode3": 7700,
                "mode4": 1,
                "status": 2,
            },
        }
    }
    snap = parse_srs_payload(json.dumps(payload).encode("utf-8"), received_at=42.5)
    assert snap is not None
    assert snap.unit == "FA-18C_hornet"
    assert snap.coalition == 2
    assert snap.selected_radio == 1
    assert snap.ptt is True
    assert snap.received_at == 42.5
    assert snap.iff == SrsIffState(mode1=51, mode3=7700, mode4=True, ident=True)
    assert len(snap.radios) == 4
    assert snap.radios[0] == SrsRadioChannel(
        index=2,
        name="Intercom",
        freq_mhz=0.0,
        modulation="INTERCOM",
        sec_freq_mhz=0.0,
        encrypted=False,
        selected=False,
    )
    assert snap.radios[1].freq_mhz == 251.0
    assert snap.radios[1].sec_freq_mhz == 243.0
    assert snap.radios[1].encrypted is True
    assert snap.radios[2].name == ""
    assert snap.radios[2].freq_mhz == 131.5
    assert snap.radios[2].modulation == "FM"
    assert snap.radios[3].freq_mhz == 0.0
    assert snap.radios[3].modulation == "AM"

    # Top-level payload with non-dict iff, non-list radios, non-str unit, bools, and NaN timestamp
    minimal = parse_srs_payload(
        json.dumps(
            {
                "unit": 999,
                "coalition": True,
                "selected": "bad",
                "ptt": False,
                "radios": "bad",
                "iff": "bad",
            }
        ),
        received_at=math.nan,
    )
    assert minimal == SrsRadioSnapshot(received_at=0.0)

    # Explicit ident=False and non-bool/int mode4
    explicit_iff = parse_srs_payload(
        json.dumps({"iff": {"mode1": True, "mode3": -1, "mode4": "yes", "ident": False}})
    )
    assert explicit_iff is not None
    assert explicit_iff.iff == SrsIffState(mode1=-1, mode3=-1, mode4=False, ident=False)


def test_format_srs_summary_all_branches() -> None:
    assert format_srs_summary(None) == ""
    snap = SrsRadioSnapshot(
        ptt=True,
        radios=(
            SrsRadioChannel(index=0, name="Intercom", freq_mhz=0.0, modulation="INTERCOM"),
            SrsRadioChannel(index=1, name="COMM1", freq_mhz=251.0, modulation="AM", selected=True),
            SrsRadioChannel(index=2, name="", freq_mhz=131.5, modulation="FM", selected=False),
        ),
        iff=SrsIffState(mode3=7700, ident=True),
    )
    text = format_srs_summary(snap)
    assert text == "*COMM1 251.000 AM | R2 131.500 FM | IFF M3=7700 IDENT | PTT"

    quiet = SrsRadioSnapshot(
        ptt=False,
        radios=(),
        iff=SrsIffState(mode3=1200, ident=False),
    )
    assert format_srs_summary(quiet) == "IFF M3=1200"
    assert format_srs_summary(SrsRadioSnapshot()) == ""


def test_srs_listener_lifecycle_errors_and_polling(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[_FakeUdpSocket] = []

    def make_sock(packets: list[bytes | Exception], fail_bind: bool = False) -> Any:
        def _factory() -> _FakeUdpSocket:
            sock = _FakeUdpSocket(packets, fail_bind=fail_bind)
            created.append(sock)
            return sock

        return _factory

    # Disabled by default; poll/stop safe before start
    ticks = iter([10.0, 20.0, 30.0, 40.0])
    packets: list[bytes | Exception] = [
        b"not json",
        json.dumps({"unit": "F-16C_50", "ptt": False, "radios": []}).encode("utf-8"),
        json.dumps({"unit": "F-16C_50", "ptt": True, "radios": []}).encode("utf-8"),
    ]
    listener = SrsTelemetryListener(
        socket_factory=make_sock(packets),
        clock=lambda: next(ticks),
    )
    assert not listener.running
    assert listener.latest() is None
    assert listener.poll() is None
    listener.stop()

    # Start binds once and is idempotent
    assert listener.start() is True
    assert getattr(listener, "running") is True  # noqa: B009
    assert listener.start() is True
    assert len(created) == 1
    assert created[0].bound == ("127.0.0.1", 7082)
    assert created[0].blocking is False

    # Poll drains invalid + valid packets and keeps latest
    snap = listener.poll(max_packets=16)
    assert snap is not None
    assert snap.unit == "F-16C_50"
    assert snap.ptt is True
    assert snap.received_at == 30.0
    assert listener.latest() is snap

    # Loop bound cap (when packets >= max_packets without BlockingIOError)
    created[0].packets.append(json.dumps({"unit": "F-14B"}).encode("utf-8"))
    created[0].packets.append(json.dumps({"unit": "A-10C"}).encode("utf-8"))
    capped = listener.poll(max_packets=1)
    assert capped is not None
    assert capped.unit == "F-14B"

    listener.stop()
    assert listener.running is False
    assert created[0].closed is True

    # Bind OSError closes socket cleanly and returns False
    bad_bind = SrsTelemetryListener(socket_factory=make_sock([], fail_bind=True))
    assert bad_bind.start() is False
    assert bad_bind.running is False
    assert created[-1].closed is True

    # Factory OSError before socket exists returns False
    def fail_factory() -> _FakeUdpSocket:
        raise OSError("no sockets")

    bad_factory = SrsTelemetryListener(socket_factory=fail_factory)
    assert bad_factory.start() is False
    assert bad_factory.running is False

    # Default socket factory wires AF_INET + SOCK_DGRAM
    fake_default = _FakeUdpSocket()
    monkeypatch.setattr(socket, "socket", lambda _af, _st: fake_default)
    assert srs_telemetry._default_udp_socket() is fake_default


# ---------------------------------------------------------------------------
# 4. Core Voice: Zero-Regex Cleanup, Live Hotwords & Steady-Noise Rejector
# ---------------------------------------------------------------------------


def test_core_voice_zero_regex_cleanup_and_wake_matching() -> None:
    assert "sherpa-parakeet" in VOICE_MODELS
    assert "sherpa-zipformer" in VOICE_MODELS
    assert STT_BACKENDS == ("auto", "sherpa", "faster_whisper")

    # Zero English homophone replacement tables: ASR text passes through untouched.
    assert clean_transcript("  gear\n  down  ") == "gear down"
    assert clean_transcript("Hey Joker, brake lock.") == "Hey Joker, brake lock."
    assert clean_transcript("pop the speed break") == "pop the speed break"
    assert clean_transcript("   ") == ""
    assert clean_transcript("[BLANK_AUDIO]") == ""
    assert clean_transcript("... --- , ! ?") == ""
    assert len(clean_transcript("a" * 9000)) == 8000

    # Clean exact case-insensitive callsign match (ZERO Whisper homophone dictionary).
    assert match_wake_word("Joker, lock up the bandit.") == "lock up the bandit."
    assert match_wake_word("Hey Joker what's my fuel") == "what's my fuel"
    assert match_wake_word("okay joker: gear down") == "gear down"
    assert match_wake_word("Joker.") == ""
    assert match_wake_word("Choker, flaps up") is None
    assert match_wake_word("Yoker, gear down") is None
    assert match_wake_word("Jokah, status") is None
    assert match_wake_word("Jokerman, go") is None
    assert match_wake_word("lock up the joker") is None


def test_build_live_hotwords_and_steady_noise_filler_all_branches() -> None:
    assert build_live_hotwords("FA-18C_hornet", max_words=0) == ()

    hw = build_live_hotwords(
        "FA-18C_hornet",
        airfields=("Batumi", "batumi", "x", "  ...  "),
        callsigns=("Overlord 1-1",),
        stores=("AIM-120C", "A" * 60),
        gaze_names=("CVN-74_Stennis",),
        max_words=10,
    )
    assert hw[0] == "Joker"
    assert "FA-18C hornet" in hw
    assert "CVN-74 Stennis" in hw
    assert "Overlord 1-1" in hw
    assert "Batumi" in hw
    assert "AIM-120C" in hw
    assert "A" * 48 in hw
    assert len(hw) == 10
    assert len({w.lower() for w in hw}) == 10

    # Exhaust all candidates cleanly without hitting max_words cap.
    all_hw = build_live_hotwords("F-16C", max_words=200)
    assert "Auto CMS" in all_hw
    assert "Fox Three" in all_hw
    assert len(all_hw) < 200

    # Steady-noise filler rejector branches
    assert is_steady_noise_filler("", (100.0, 100.0, 100.0, 100.0)) is False
    assert is_steady_noise_filler("one two three four", (100.0, 100.0, 100.0, 100.0)) is False
    assert is_steady_noise_filler("hi", (100.0, 100.0, 100.0)) is False
    assert is_steady_noise_filler("thank you", (100.0, 110.0, 105.0, 120.0, 115.0)) is True
    assert is_steady_noise_filler("gear down", (20.0, 25.0, 30.0, 450.0, 300.0)) is False
    assert is_steady_noise_filler("uh", (0.0, 0.0, 0.0, 0.0)) is True
    assert is_steady_noise_filler("go", (0.0, 0.0, 50.0, 200.0)) is False


# ---------------------------------------------------------------------------
# 5. Adapter Voice: AlwaysOpenRingCapture & SherpaOnnxTranscriber (100% branch)
# ---------------------------------------------------------------------------


def test_rms_profile_and_peak_normalization_all_branches() -> None:
    assert compute_rms_profile([], 20) == ()
    assert compute_rms_profile([0.5, -0.5], 0) == ()
    short = compute_rms_profile([0.5, -0.5], 20)
    assert len(short) == 2
    assert short[0] == pytest.approx(0.5)
    prof = compute_rms_profile([0.5, -0.5] * 10 + [0.0] * 20, 20)
    assert len(prof) == 20
    assert prof[0] == pytest.approx(0.5)
    assert prof[-1] == pytest.approx(0.0)

    assert normalize_float32_to_pcm16([]) == b""
    # Quiet mic (0.002 < peak < 0.25) gets peak-normalized upward.
    quiet_pcm = normalize_float32_to_pcm16([0.05, -0.05], target_peak=0.6, max_gain=10.0)
    q0, q1 = struct.unpack("<2h", quiet_pcm)
    assert q0 == pytest.approx(round(0.5 * 32767), abs=2)
    assert q1 == -q0

    # Near-silent floor (<= 0.002) is NOT amplified.
    floor_pcm = normalize_float32_to_pcm16([0.001, -0.001])
    f0, _f1 = struct.unpack("<2h", floor_pcm)
    assert abs(f0) < 50

    # Loud / clipped signal (>= 0.25) keeps unity gain and clamps cleanly to int16 bounds.
    loud_pcm = normalize_float32_to_pcm16([1.5, -1.5])
    assert struct.unpack("<2h", loud_pcm) == (32767, -32767)


def test_always_open_ring_capture_all_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", fail_import)
    with pytest.raises(DcsctlError, match="uv sync --extra voice"):
        AlwaysOpenRingCapture().open()

    streams: list[Any] = []

    class _FakeInputStream:
        def __init__(self, *, fail_stop: bool = False, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.fail_stop = fail_stop
            self.events: list[str] = []

        def start(self) -> None:
            self.events.append("start")

        def stop(self) -> None:
            self.events.append("stop")
            if self.fail_stop:
                raise RuntimeError("stop err")

        def close(self) -> None:
            self.events.append("close")

    fail_flag = {"stop": False}

    def make_stream(**kwargs: Any) -> _FakeInputStream:
        st = _FakeInputStream(fail_stop=fail_flag["stop"], **kwargs)
        streams.append(st)
        return st

    fake_sd = types.SimpleNamespace(InputStream=make_stream)
    monkeypatch.setattr(importlib, "import_module", lambda _n: fake_sd)

    rms_seen: list[float] = []

    def on_rms(val: float) -> None:
        rms_seen.append(val)
        if len(rms_seen) == 2:
            raise RuntimeError("ui glitch")

    cap = AlwaysOpenRingCapture(pre_roll_ms=300, on_rms=on_rms)
    cap.open()
    cap.open()  # Idempotent: keeps single shared-mode stream open.
    assert len(streams) == 1
    assert streams[0].kwargs["dtype"] == "float32"
    assert streams[0].kwargs["samplerate"] == SAMPLE_RATE_HZ
    assert streams[0].kwargs["blocksize"] == FRAME_SAMPLES

    cb = streams[0].kwargs["callback"]

    # Empty chunk ignored; 2D list & numpy-like reshape object supported.
    cb([], 0, None, None)

    class _FakeNdArray:
        def __init__(self, vals: list[float]) -> None:
            self._vals = vals

        def reshape(self, _n: int) -> _FakeNdArray:
            return self

        def tolist(self) -> list[float]:
            return list(self._vals)

    # Pre-roll frames arrive BEFORE PTT press (start()).
    cb(_FakeNdArray([0.05] * 20), 20, None, None)
    cb([[0.1], [-0.1]] * 10, 20, None, None)
    assert len(rms_seen) == 2

    # PTT press immediately snapshots pre-roll without reopening stream.
    cap.start()
    assert len(streams) == 1
    cb([0.5, -0.5] * 10, 20, None, None)

    # Capture without on_rms callback & hitting MAX_RECORD_BYTES cap.
    cap._on_rms = None
    cap._recorded_samples = MAX_RECORD_BYTES // 2
    cb([0.2, -0.2], 2, None, None)

    pcm = cap.stop()
    assert len(pcm) == 120  # (20 + 20 + 20) samples * 2 bytes
    assert len(cap.last_rms_slices) == 20
    # Stream remains OPEN after stop() so next PTT has zero open lag.
    assert streams[0].events == ["start"]

    # Close cleanly stops and closes persistent stream (even if stop() fails).
    cap.close()
    assert streams[0].events == ["start", "stop", "close"]
    cap.close()

    fail_flag["stop"] = True
    cap2 = AlwaysOpenRingCapture()
    cap2.open()
    with pytest.raises(RuntimeError, match="stop err"):
        cap2.close()
    assert streams[1].events == ["start", "stop", "close"]


def _make_sherpa_weights(base: Path, *, with_int8: bool = True) -> None:
    base.mkdir(parents=True, exist_ok=True)
    (base / "tokens.txt").write_text("<blk> 0\n", encoding="utf-8")
    (base / "encoder-epoch.onnx").write_bytes(b"fp32")
    (base / "decoder-epoch.onnx").write_bytes(b"fp32")
    (base / "joiner-epoch.onnx").write_bytes(b"fp32")
    if with_int8:
        (base / "encoder-epoch.int8.onnx").write_bytes(b"int8")
        (base / "decoder-epoch.int8.onnx").write_bytes(b"int8")
        (base / "joiner-epoch.int8.onnx").write_bytes(b"int8")


def test_sherpa_onnx_model_resolution_and_availability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # _resolve_model_files branches: missing dir, env var, win32 vs linux, missing tokens/onnx
    monkeypatch.delenv("DCSCTL_SHERPA_MODEL_DIR", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    assert SherpaOnnxTranscriber()._resolve_model_files("sherpa-parakeet") is None
    monkeypatch.setattr(sys, "platform", "linux")
    assert SherpaOnnxTranscriber()._resolve_model_files("sherpa-parakeet") is None

    env_root = tmp_path / "env_models"
    env_root.mkdir()
    monkeypatch.setenv("DCSCTL_SHERPA_MODEL_DIR", str(env_root))
    assert SherpaOnnxTranscriber()._resolve_model_files("sherpa-parakeet") is None
    (env_root / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    assert SherpaOnnxTranscriber()._resolve_model_files("sherpa-parakeet") is None

    # Explicit model dir with model subdir & INT8 preference
    sub = tmp_path / "models" / "sherpa-parakeet"
    _make_sherpa_weights(sub, with_int8=True)
    tr = SherpaOnnxTranscriber(model_dir=tmp_path / "models")
    resolved = tr._resolve_model_files("sherpa-parakeet")
    assert resolved is not None
    assert resolved[1].endswith("encoder-epoch.int8.onnx")

    # is_available checks both package spec and weights
    monkeypatch.setattr(importlib.util, "find_spec", lambda _n: None)
    assert tr.is_available("sherpa-parakeet") is False
    monkeypatch.setattr(importlib.util, "find_spec", lambda _n: object())
    assert tr.is_available("sherpa-parakeet") is True
    assert SherpaOnnxTranscriber(model_dir=tmp_path / "missing").is_available() is False


def test_sherpa_onnx_transcribe_warmup_hotwords_and_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = tmp_path / "models" / "sherpa-parakeet"
    _make_sherpa_weights(sub, with_int8=True)
    tr = SherpaOnnxTranscriber(model_dir=tmp_path / "models")

    # Missing sherpa_onnx package raises clear DcsctlError
    def fail_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", fail_import)
    with pytest.raises(DcsctlError, match="Sherpa-ONNX is not installed"):
        tr.transcribe(b"\x00\x00", "sherpa-parakeet")

    loads: list[dict[str, Any]] = []
    stream_calls: list[dict[str, Any]] = []
    waveforms: list[tuple[int, int]] = []

    class _FakeStream:
        def __init__(self) -> None:
            self.result = types.SimpleNamespace(text="  Fox Two  ")

        def accept_waveform(self, sr: int, buf: list[float]) -> None:
            waveforms.append((sr, len(buf)))

    class _FakeRecognizer:
        @classmethod
        def from_transducer(cls, **kwargs: Any) -> _FakeRecognizer:
            loads.append(kwargs)
            return cls()

        def create_stream(self, **kwargs: Any) -> _FakeStream:
            stream_calls.append(kwargs)
            return _FakeStream()

        def decode_stream(self, _stream: _FakeStream) -> None:
            pass

    fake_sherpa = types.SimpleNamespace(OfflineRecognizer=_FakeRecognizer)
    monkeypatch.setattr(importlib, "import_module", lambda _n: fake_sherpa)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _n: object())

    empty_tr = SherpaOnnxTranscriber(model_dir=tmp_path / "missing")
    with pytest.raises(DcsctlError, match="model files not found"):
        empty_tr.transcribe(b"\x00\x00", "sherpa-parakeet")

    # Parakeet load (nemo_transducer + num_threads=2 + hotwords_score=1.5 + 0.5 s warmup)
    assert tr.transcribe(b"", "sherpa-parakeet") == ""
    assert len(loads) == 1
    assert loads[0]["num_threads"] == 2
    assert loads[0]["provider"] == "cpu"
    assert loads[0]["hotwords_score"] == 1.5
    assert loads[0]["model_type"] == "nemo_transducer"
    assert waveforms == [(16_000, 8_000)]

    # Cached recognizer reused without hotwords, then with deduplicated hotwords
    pcm = struct.pack("<4h", 1000, -1000, 500, -500)
    assert tr.transcribe(pcm, "sherpa-parakeet") == "Fox Two"
    assert len(loads) == 1
    assert stream_calls[-1] == {}

    tr.set_hotwords(["  Joker ", "joker", "", "Auto CMS"])
    assert tr.transcribe(pcm, "sherpa-parakeet") == "Fox Two"
    assert stream_calls[-1] == {"hotwords": "Joker/Auto CMS"}

    # Zipformer model loads with empty model_type and auto-generates bpe.vocab
    zip_dir = tmp_path / "models" / "sherpa-zipformer"
    _make_sherpa_weights(zip_dir, with_int8=False)
    (zip_dir / "tokens.txt").write_text("<blk> 0\nA 1\nB 2\nC 3\n", encoding="utf-8")
    assert tr.transcribe(pcm, "sherpa-zipformer") == "Fox Two"
    assert (zip_dir / "bpe.vocab").is_file()
    assert len(loads) == 2
    assert loads[1]["model_type"] == ""
    assert loads[1]["modeling_unit"] == "bpe"

    # create_transcriber factory: faster_whisper, sherpa, auto (available vs fallback)
    assert isinstance(create_transcriber("faster_whisper"), FasterWhisperTranscriber)
    assert isinstance(create_transcriber("sherpa", str(tmp_path / "models")), SherpaOnnxTranscriber)
    assert isinstance(create_transcriber("auto", str(tmp_path / "models")), SherpaOnnxTranscriber)
    assert isinstance(
        create_transcriber("auto", str(tmp_path / "missing")), FasterWhisperTranscriber
    )


def test_hpf_rms_agc_and_wasapi_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    hum_voice = [
        0.05 + 0.02 * math.sin(2.0 * math.pi * 440.0 * i / SAMPLE_RATE_HZ) for i in range(640)
    ]
    hpf_pcm = normalize_float32_to_pcm16(hum_voice)
    assert len(hpf_pcm) == 640 * 2
    unpacked = struct.unpack(f"<{640}h", hpf_pcm)
    assert abs(sum(unpacked[320:]) / 320.0) < 1000.0
    assert max(abs(x) for x in unpacked[320:]) > 3000

    seen_dev: list[Any] = []

    class _Stream:
        def __init__(self, **kw: Any) -> None:
            seen_dev.append(kw.get("device"))
            if kw.get("device") == 7:
                raise RuntimeError("wasapi busy")

        def start(self) -> None:
            pass

    fake_sd = types.SimpleNamespace(
        InputStream=_Stream,
        query_hostapis=lambda: [{"name": "Windows WASAPI", "default_input_device": 7}],
    )
    monkeypatch.setattr(importlib, "import_module", lambda _n: fake_sd)
    cap = AlwaysOpenRingCapture()
    cap.open()
    assert seen_dev == [7, None]


def test_adversarial_radar_bios_fc3_and_pinned_gaze(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dcsctl.adapters import world_state as ws  # noqa: PLC0415
    from dcsctl.assists import combat_profiles as cp  # noqa: PLC0415
    from dcsctl.core.radar import parse_indicators_radar_state  # noqa: PLC0415

    # P0 #1: F-16C MASTER_ARM_SW (0=SIM, 1=SAFE, 2=ARM) vs Hornet (0=SAFE, 1=ARM)
    vals: dict[str, int] = {"MASTER_ARM_SW": 1}
    monkeypatch.setattr(ws, "_read_int_field", lambda _c, _m, k: vals.get(k))
    assert ws._read_bios_master_arm(None, None, "F-16C_50") == "SAFE"  # type: ignore[arg-type]
    assert ws._read_bios_master_arm(None, None, "FA-18C_hornet") == "ARM"  # type: ignore[arg-type]
    vals["MASTER_ARM_SW"] = 2
    assert ws._read_bios_master_arm(None, None, "F-16C_50") == "ARM"  # type: ignore[arg-type]
    vals["MASTER_ARM_SW"] = 0
    assert ws._read_bios_master_arm(None, None, "F-16C_50") == "SIM"  # type: ignore[arg-type]
    assert ws._read_bios_master_arm(None, None, "FA-18C_hornet") == "SAFE"  # type: ignore[arg-type]

    # P0 #2: FC3 Display Zoom Out increases range scale, Zoom In decreases range scale
    for ac in ("F-15C", "Su-27", "Su-33", "MiG-29S", "F-5E-3_FC"):
        prof = cp.combat_profile_for(ac)
        assert prof is not None
        assert prof.range_inc_query == "Radar | Display Zoom Out"
        assert prof.range_dec_query == "Radar | Display Zoom In"

    # P0 #4 + P1 #12 + P1 #13: Indicators radar parser fixes
    f5 = parse_indicators_radar_state("[PARAMS]\nRADAR_MODE:2.000000\n")
    assert f5["mode"] == "ACQ"
    assert f5["power"] == "opr"
    f16_nav = parse_indicators_radar_state(
        "[IND 1]\nHUD_Window10_SlantRange=012.3\n[IND 4]\nRange_Scale_Value=40\n"
    )
    assert f16_nav["range_scale_nm"] == 40
    assert "locked" not in f16_nav
    f16_lock = parse_indicators_radar_state("[IND 1]\nHUD_Window10_SlantRange=F012.3\n")
    assert f16_lock["locked"] is True
    assert f16_lock["locked_range_nm"] == 12.3
    f14 = parse_indicators_radar_state("[IND 4]\nTID_tgt_1={a}\nTID_tgt_25={static}\n")
    assert f14["track_count"] == 1

    # P1 #14: One-shot session/aircraft-scoped pinned gaze
    from dcsctl.core.gaze import WorldGazeCandidate  # noqa: PLC0415

    eng = ws.WorldEngine()
    gaze = WorldGazeCandidate(
        name="Bandit-1",
        unit_type="MiG-29S",
        category="air",
        coalition="hostile",
        range_nm=12.0,
        look_deg=2.0,
        alt_ft=15000.0,
        speed_kt=450.0,
    )
    eng._latest = ws.WorldSnapshot(session="s1", aircraft="FA-18C_hornet", hostile_gaze=(gaze,))
    eng.pin_gaze_snapshot()
    assert eng.consume_pinned_hostile_gaze("s2", "FA-18C_hornet") == ()
    eng.pin_gaze_snapshot()
    assert eng.consume_pinned_hostile_gaze("s1", "F-16C_50") == ()
    eng.pin_gaze_snapshot()
    assert eng.consume_pinned_hostile_gaze("s1", "FA-18C_hornet") == (gaze,)
    assert eng.consume_pinned_hostile_gaze("s1", "FA-18C_hornet") == ()
    eng.pin_gaze_snapshot()
    eng.clear_pinned_gaze()
    assert eng.pinned_hostile_gaze() == ()


def test_adversarial_comms_tune_poll_and_voice_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading  # noqa: PLC0415

    from dcsctl.adapters import native_commands as nc  # noqa: PLC0415

    # P1 #6 & #8: Structured station selection + AM/FM modulation match
    status = {
        "flight.stations.1": "STN|CARRIER|265.000|AM|74X",
        "flight.stations.2": "Batumi|AIRFIELD|131.000|AM|",
        "flight.stations.3": "Wizard11|AWACS|264.000|AM|",
    }
    af_hit = nc._pick_station_target(status, "atc", "airfield", None)
    assert af_hit is not None
    assert "Batumi" in af_hit[2]
    cv_hit = nc._pick_station_target(status, "atc", "carrier", None)
    assert cv_hit is not None
    assert "STN" in cv_hit[2]
    fm_hit = nc._pick_station_target(status, "tune", "", 40.5)
    assert fm_hit is not None
    assert fm_hit[1] == "FM"
    assert nc._freq_matches((265.0, "AM", True), 265.0, "AM") is True
    assert nc._freq_matches((265.0, "FM", True), 265.0, "AM") is False
    assert nc._freq_matches((265.0, "AM", False), 265.0, "AM") is False

    # P0 #3: _poll_radio_reply waits past Player: TX until Marshal replies
    tsv = tmp_path / "dcsctl" / "radio-messages.tsv"
    tsv.parent.mkdir(parents=True)
    tsv.write_text("1\tsess1\n", encoding="utf-8")
    stop = threading.Event()
    calls = {"n": 0}

    def fake_wait(_s: float) -> bool:
        calls["n"] += 1
        if calls["n"] == 1:
            tsv.write_text(
                "1\tsess1\n10.0\tradio\tPlayer: Marshal, -101, Inbound\n",
                encoding="utf-8",
            )
        elif calls["n"] == 3:
            tsv.write_text(
                "1\tsess1\n"
                "10.0\tradio\tPlayer: Marshal, -101, Inbound\n"
                "12.0\tradio\t101, Marshal, BRC 310, case 1 recovery\n",
                encoding="utf-8",
            )
        return False

    monkeypatch.setattr(stop, "wait", fake_wait)
    replies = nc._poll_radio_reply(tmp_path, "sess1", 0, stop)
    assert any("Marshal, BRC 310" in line for line in replies)

    # P1 #15/#16/#18: Loud mic attenuation, no sample-0 click, close on start fail, warm()
    loud = [0.95 * math.sin(2.0 * math.pi * 440.0 * i / SAMPLE_RATE_HZ) for i in range(640)]
    loud_pcm = normalize_float32_to_pcm16(loud)
    loud_u = struct.unpack(f"<{640}h", loud_pcm)
    assert max(abs(x) for x in loud_u) < 28000
    dc_step = [0.5] * 64
    dc_u = struct.unpack("<64h", normalize_float32_to_pcm16(dc_step))
    assert abs(dc_u[0]) == 0

    closed: list[int] = []

    class _FailStartStream:
        def __init__(self, **kw: Any) -> None:
            self.dev = kw.get("device")

        def start(self) -> None:
            if self.dev == 5:
                raise RuntimeError("exclusive")

        def close(self) -> None:
            closed.append(int(self.dev or -1))

    fake_sd = types.SimpleNamespace(
        InputStream=_FailStartStream,
        query_hostapis=lambda: [{"name": "Windows WASAPI", "default_input_device": 5}],
    )
    monkeypatch.setattr(importlib, "import_module", lambda _n: fake_sd)
    AlwaysOpenRingCapture().open()
    assert closed == [5]

    warmed: list[str] = []
    sherpa = SherpaOnnxTranscriber()
    monkeypatch.setattr(sherpa, "_get_recognizer", warmed.append)
    sherpa.warm("sherpa-parakeet")
    assert warmed == ["sherpa-parakeet"]


def test_hook_tune_off_unchanged_and_params_priority(hook_lua: Any) -> None:
    hook_lua.execute(r"""
      radio_on = false
      radio_freq = 305000000
      Export.GetDevice = function(id)
        if id == 38 then
          return {
            is_on = function() return radio_on end,
            get_frequency = function() return radio_freq end,
            get_modulation = function() return 0 end,
            set_frequency = function(_self, hz)
              if radio_on and hz == 265000000 then radio_freq = hz end
            end,
            set_modulation = function() end,
          }
        end
        return nil
      end
      net = {
        dostring_in = function(env, code)
          if env ~= 'export' then return '' end
          local chunk = assert(loadstring(code))
          setfenv(chunk, {
            pcall = pcall,
            type = type,
            tostring = tostring,
            ipairs = ipairs,
            string = string,
            table = table,
            list_cockpit_params = function()
              return 'FRICTION:0.5\nRADAR_MODE:2.0\nRADAR_TDC_RANGE:10.0\n'
            end,
            list_indication = function(idx)
              if idx == 0 then
                return '-------------------------\nRadar_mode\nRWS\n'
              end
              return ''
            end,
          })
          return chunk()
        end,
      }
      local function req(line)
        files['test/dcsctl\\request.txt'] = line
        now = now + 0.25
        callbacks.onSimulationFrame()
        return files['test/dcsctl\\status.txt'] or ''
      end
      callbacks.onSimulationStart()
      res_off = req('1 1234-10000-0 1 10 tune 38,265000000,0\n')
      radio_on = true
      res_unch = req('1 1234-10000-0 2 10 tune 38,251000000,0\n')
      res_ok = req('1 1234-10000-0 3 10 tune 38,265000000,0\n')
      now = now + 2.0
      callbacks.onSimulationFrame()
    """)
    assert "rejected: radio is off" in hook_lua.globals().res_off
    assert "tune 38 unchanged 305.000" in hook_lua.globals().res_unch
    assert "tune 38 265.000 AM" in hook_lua.globals().res_ok
    ind = hook_lua.globals().files["test/dcsctl\\indicators.txt"]
    assert "[PARAMS]" in ind
    assert "[IND 0]" in ind
    assert ind.index("[PARAMS]") < ind.index("[IND 0]")
    assert "RADAR_MODE:2.0" in ind
    assert "FRICTION" not in ind
