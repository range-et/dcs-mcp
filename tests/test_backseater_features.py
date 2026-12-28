# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for unified Backseater + autonomous flyer Slate modules (Phases 1-4)."""

from __future__ import annotations

import subprocess
import sys
import tkinter as tk
import types
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import chat_ui, dcs_runtime, flight_observation, slash_commands
from dcsctl.adapters import coach as coach_adapter
from dcsctl.adapters import highlight as highlight_adapter
from dcsctl.adapters import tactical as tactical_adapter
from dcsctl.adapters import tts as tts_adapter
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.clickable import (
    ClickableSwitch,
    find_clickable_switch,
    parse_clickabledata,
    validate_highlight_target,
)
from dcsctl.core.coach import (
    CoachState,
    advance_coach_state,
    evaluate_telemetry_check,
    step_verified,
)
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.tactical import (
    TacticalAirbase,
    TacticalContact,
    compute_bra,
    format_gci_picture,
    nearest_friendly_divert,
    parse_tactical_tsv,
)
from dcsctl.core.tts import enqueue_utterance, sanitize_for_speech
from dcsctl.core.workflows import WorkflowSpec, WorkflowStep


def test_clickable_parsing_search_and_highlight_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = (
        'elements["PNT_404"] = default_3_position_tumb('
        '_("Battery Switch, ON/OFF/ORIDE"), devices.ELEC, 3001, 404)\n'
        'elements["PNT_404"] = default_3_position_tumb('
        '_("Duplicate ignored"), devices.ELEC, 3001, 404)\n'
        'elements["PNT_49"] = default_2_position_tumb('
        '_("Master Arm Switch, ARM/SAFE"), devices.SMS, 3003, 49)\n'
    )
    switches = parse_clickabledata(sample)
    assert len(switches) == 2
    assert switches[0].element_name == "PNT_404"
    assert find_clickable_switch(switches, "   ") == ()
    assert find_clickable_switch(switches, "battery switch")[0].element_name == "PNT_404"
    assert find_clickable_switch(switches, "nonexistent") == ()

    assert validate_highlight_target(1, "PNT_404") == "1_PNT_404"
    with pytest.raises(InvalidInputError, match="between 1 and 99"):
        validate_highlight_target(0, "PNT_404")
    with pytest.raises(InvalidInputError, match="Invalid cockpit element"):
        validate_highlight_target(1, "bad;os.execute()")

    assert highlight_adapter.load_aircraft_clickable(tmp_path, "F-15C") == ()
    assert highlight_adapter.load_aircraft_clickable(tmp_path, "FA-18C_hornet") == ()
    target = tmp_path / "Mods" / "aircraft" / "FA-18C" / "Cockpit" / "Scripts" / "clickabledata.lua"
    target.parent.mkdir(parents=True)
    target.write_text(sample, encoding="utf-8")
    loaded = highlight_adapter.load_aircraft_clickable(tmp_path, "FA-18C_hornet")
    assert len(loaded) == 2

    calls: list[tuple[Path, str]] = []

    def fake_locked(profile: Path, line: str, **_kw: object) -> tuple[int, dict[str, str]]:
        calls.append((profile, line))
        seq = len(calls)
        return seq, {"request_seq": str(seq), "last": line}

    monkeypatch.setattr(dcs_runtime, "send_locked_request", fake_locked)
    assert highlight_adapter.send_highlight(tmp_path, 2, "PNT_49") == 1
    assert highlight_adapter.clear_highlight(tmp_path, 2) == 2
    assert calls == [(tmp_path, "highlight 2_PNT_49"), (tmp_path, "unhighlight 2")]
    with pytest.raises(InvalidInputError, match="between 1 and 99"):
        highlight_adapter.clear_highlight(tmp_path, 100)


def test_tactical_tsv_bra_gci_divert_and_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(InvalidInputError, match="Empty"):
        parse_tactical_tsv("   ")
    with pytest.raises(InvalidInputError, match="Invalid tactical"):
        parse_tactical_tsv("2\tsess\t10.0\n")

    tsv = (
        "1\tsess-1\t42.5\n"
        "PLAYER\t2\n"
        "CONTACT\tMiG-1\tMiG-29A\t1\t20000.0\t3048.0\t0.0\t200.0\t0.0\t0.0\n"
        "CONTACT\tClose-1\tSu-27\t1\t0.0\t1524.0\t3000.0\t0.0\t0.0\t0.0\n"
        "CONTACT\tWing-1\tF-15C\t2\t100.0\t1000.0\t100.0\t0.0\t0.0\t0.0\n"
        "AIRBASE\tKutaisi\t2\t18520.0\t50.0\t0.0\n"
        "EVENT\t1\t40.0\tPlayer\tMiG-1\tAIM-120C\n"
        "EVENT\t8\t42.0\tPlayer\tMiG-1\tAIM-120C\n"
        "IGNORED\trow\n"
    )
    snap = parse_tactical_tsv(tsv)
    assert snap.session == "sess-1"
    assert len(snap.contacts) == 3
    assert len(snap.airbases) == 1
    assert [e.kind for e in snap.events] == ["SHOT", "DEAD"]

    bra = compute_bra(0.0, 0.0, 0.0, 18520.0, 3048.0, 0.0)
    assert bra["bearing_deg"] == 0.0
    assert bra["range_nm"] == 10.0
    assert bra["clock"] == 12

    picture = format_gci_picture(
        snap.contacts, own_coalition=2, own_x=0.0, own_z=0.0, own_heading_deg=0.0
    )
    assert "Alpha (Su-27): 3 o'clock" in picture
    assert "Bravo (MiG-29A): BRA 000" in picture
    friendly_only = (
        TacticalContact(name="W", type_name="F-15C", coalition=2, x=0.0, y=0.0, z=0.0),
    )
    assert "Picture clean" in format_gci_picture(
        friendly_only, own_coalition=2, own_x=0.0, own_z=0.0, own_heading_deg=0.0
    )

    assert nearest_friendly_divert((), 0.0, 0.0, 0.0) is None
    ab = (TacticalAirbase(name="Kutaisi", coalition=2, x=18520.0, y=50.0, z=0.0),)
    divert_nose = nearest_friendly_divert(ab, 0.0, 0.0, 0.0, fuel_kg=100.0)
    assert divert_nose is not None
    assert divert_nose["turn"] == "on nose"
    assert divert_nose["has_enough_fuel"] is True
    divert_right = nearest_friendly_divert(ab, 0.0, 0.0, 300.0, fuel_kg=10.0)
    assert divert_right is not None
    assert divert_right["turn"] == "right"
    assert divert_right["has_enough_fuel"] is False
    divert_left = nearest_friendly_divert(ab, 0.0, 0.0, 60.0)
    assert divert_left is not None
    assert divert_left["turn"] == "left"
    assert divert_left["has_enough_fuel"] is None


def test_tactical_fetch_adapter_errors_and_freshness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tsv = (
        "1\tsess-1\t42.5\n"
        "PLAYER\t2\n"
        "CONTACT\tMiG-1\tMiG-29A\t1\t20000.0\t3048.0\t0.0\t200.0\t0.0\t0.0\n"
    )
    monkeypatch.setattr(dcs_runtime, "send_request", lambda *_a, **_k: 1)
    monkeypatch.setattr(dcs_runtime, "wait_for", lambda *_a, **_k: False)
    monkeypatch.setattr(
        dcs_runtime, "bridge_status", lambda _p: {"request_seq": "1", "session": "sess-1"}
    )
    with pytest.raises(DcsctlError, match="Timed out"):
        tactical_adapter.fetch_tactical_snapshot(tmp_path)

    monkeypatch.setattr(dcs_runtime, "wait_for", lambda *_a, **_k: True)
    with pytest.raises(DcsctlError, match="rejected by hook"):
        tactical_adapter.fetch_tactical_snapshot(tmp_path)

    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"request_seq": "1", "session": "sess-1", "last": "tactical ready"},
    )
    with pytest.raises(DcsctlError, match="not written"):
        tactical_adapter.fetch_tactical_snapshot(tmp_path)
    out = tmp_path / "dcsctl" / "tactical.tsv"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(tsv.replace("sess-1", "old-sess"), encoding="utf-8")
    with pytest.raises(DcsctlError, match="Stale tactical"):
        tactical_adapter.fetch_tactical_snapshot(tmp_path)
    out.write_text(tsv, encoding="utf-8")
    fetched = tactical_adapter.fetch_tactical_snapshot(tmp_path)
    assert fetched.session == "sess-1"
    assert fetched.own_coalition == 2


def test_coach_evaluator_state_machine_and_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert evaluate_telemetry_check("gear > 0.9", {"gear": 1.0}) is True
    assert evaluate_telemetry_check("gear >= 0.9", {"gear": 0.9}) is True
    assert evaluate_telemetry_check("ias < 250", {"ias": 200}) is True
    assert evaluate_telemetry_check("ias <= 250", {"ias": 250}) is True
    assert evaluate_telemetry_check("mode == 1", {"mode": 1}) is True
    assert evaluate_telemetry_check("missing > 1", {}) is False
    assert evaluate_telemetry_check("bad > 1", {"bad": "nope"}) is False
    assert evaluate_telemetry_check("MASTER_ARM", {"MASTER_ARM": True}) is True

    wf = WorkflowSpec(
        workflow_id="cold_start",
        aircraft_family="FA-18C",
        title="FA-18C Cold Start",
        summary="Start jet",
        tool_protocol="p",
        steps=(
            WorkflowStep(
                phase="1. Battery",
                instruction="Turn battery ON",
                control_queries=("battery switch",),
                telemetry_checks=("battery == 1",),
            ),
            WorkflowStep(
                phase="2. APU",
                instruction="Turn APU ON",
                control_queries=("apu",),
                telemetry_checks=(),
            ),
        ),
    )
    assert step_verified(wf.steps[1], {"apu": 1}) is False

    state = CoachState(workflow_id="cold_start", aircraft_family="FA-18C", total_steps=2)
    same, msg = advance_coach_state(state, wf, {"battery": 0})
    assert same.step_index == 0
    assert "Turn battery ON" in msg

    step2, msg2 = advance_coach_state(state, wf, {"battery": 1})
    assert step2.step_index == 1
    assert "Verified 1. Battery" in msg2

    done, msg3 = advance_coach_state(step2, wf, {}, force=True)
    assert done.completed is True
    assert "all 2 steps verified" in msg3

    again, msg4 = advance_coach_state(done, wf, {})
    assert again.completed is True
    assert "already complete" in msg4

    sent: list[tuple[str, Any]] = []

    def fake_hi(_p: Path, _i: int, elem: str) -> int:
        sent.append(("hi", elem))
        return 1

    def fake_clr(_p: Path, hid: int) -> int:
        sent.append(("clr", hid))
        return 2

    monkeypatch.setattr(coach_adapter, "send_highlight", fake_hi)
    monkeypatch.setattr(coach_adapter, "clear_highlight", fake_clr)
    switches = (ClickableSwitch(element_name="PNT_404", hint="Battery Switch"),)
    assert coach_adapter.highlight_for_step(tmp_path, wf.steps[0], switches) == "PNT_404"
    assert coach_adapter.highlight_for_step(tmp_path, wf.steps[1], switches) == ""
    assert sent == [("hi", "PNT_404"), ("clr", 1)]


def test_tts_core_adapter_and_chat_ui_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cleaned = sanitize_for_speech("Gear down.\n[Debug] Aircraft: F-15C\n**Ready**")
    assert cleaned == "Gear down. Ready"
    assert sanitize_for_speech("[Debug] only debug") == ""
    spawn_spoken = sanitize_for_speech("Spawned a hostile F-4E-45MC 5 nm ahead as Joker-F-4E-1.")
    assert spawn_spoken == "Spawned a hostile F-4E-45MC 5 nautical miles ahead as Joker-F-4E-1."
    assert sanitize_for_speech(spawn_spoken) == spawn_spoken
    assert sanitize_for_speech(
        "1 nm, 12.5 NM, 444 kt, 7,409 ft, -700 fpm, 045°, 118°C, 300 kg, 2000 lbs"
    ) == (
        "1 nautical mile, 12.5 nautical miles, 444 knots, 7,409 feet, -700 feet per minute, "
        "045 degrees, 118 degrees Celsius, 300 kilograms, 2000 pounds"
    )
    assert (
        sanitize_for_speech("F-16C_50 and AIM-120C -> sent") == "F-16C 50 and AIM-120C, then sent"
    )
    assert sanitize_for_speech("Heading 045°M, 15°AoA, 212°F, 100°Celsius, 180°T") == (
        "Heading 045 degrees magnetic, 15 degrees AoA, 212 degrees Fahrenheit, "
        "100 degrees Celsius, 180 degrees true"
    )
    assert sanitize_for_speech("100 ft/s, 500 ft/min, 10 deg/s, 1200 lb/hr, 67 inHg") == (
        "100 feet per second, 500 feet per minute, 10 degrees per second, "
        "1200 pounds per hour, 67 inches of mercury"
    )

    q = enqueue_utterance((), "[Debug] ignored", "routine")
    assert q == ()
    q = enqueue_utterance(q, "Routine 1", "routine")
    q = enqueue_utterance(q, "Missile launch!", "urgent")
    assert [u.text for u in q] == ["Missile launch!", "Routine 1"]

    sapi = tts_adapter.WindowsSapiBackend()
    monkeypatch.setattr(sys, "platform", "linux")
    sapi.speak("hello")
    monkeypatch.setattr(sys, "platform", "win32")
    sapi.speak("   ")
    ran: list[dict[str, Any]] = []

    def fake_run(cmd: list[str], **kw: Any) -> Any:
        ran.append({"cmd": cmd, "kw": kw})
        return types.SimpleNamespace(returncode=0, poll=lambda: 0, terminate=lambda: None)

    monkeypatch.setattr(subprocess, "Popen", fake_run)
    sapi.speak("Splash one")
    assert ran[0]["kw"]["env"]["DCSCTL_TTS_TEXT"] == "Splash one"

    spoken: list[str] = []

    class FakeBackend:
        def speak(self, text: str) -> None:
            spoken.append(text)

    sq = tts_adapter.SpeechQueue(backend=FakeBackend())
    assert sq.speak_next() == ""
    sq.enqueue("Routine call")
    sq.enqueue("Missile 3 o'clock!", priority="urgent")
    assert sq.speak_next() == "Missile 3 o'clock!"
    sq.set_muted(True)
    assert sq.enqueue("Ignored while muted") == 0
    assert sq.speak_next() == ""
    sq.set_muted(False)
    assert spoken == ["Missile 3 o'clock!"]


def test_chat_ui_tts_readback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spoken: list[str] = []

    class FakeBackend:
        def speak(self, text: str) -> None:
            spoken.append(text)

    sq = tts_adapter.SpeechQueue(backend=FakeBackend())
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(chat_ui, "prepare_taskbar", MagicMock())
    monkeypatch.setattr(chat_ui, "set_window_icon", MagicMock())
    for name in ("Tk", "Toplevel", "Listbox", "Canvas"):
        monkeypatch.setattr(tk, name, MagicMock())
    monkeypatch.setattr(tk, "StringVar", lambda **_kwargs: MagicMock())
    monkeypatch.setattr(tk, "BooleanVar", lambda **_kwargs: MagicMock(get=lambda: False))
    widgets = (
        "Frame",
        "LabelFrame",
        "Button",
        "Label",
        "Entry",
        "Combobox",
        "Checkbutton",
        "Scrollbar",
    )
    for name in (*widgets, "Style"):
        monkeypatch.setattr(ttk, name, MagicMock())
    monkeypatch.setattr(scrolledtext, "ScrolledText", MagicMock())
    monkeypatch.setattr(messagebox, "askyesno", lambda *_a, **_k: True)
    monkeypatch.setattr(messagebox, "showerror", MagicMock())
    monkeypatch.setattr(messagebox, "showinfo", MagicMock())
    monkeypatch.setattr(chat_ui, "ThreadPoolExecutor", MagicMock())

    win = chat_ui.ChatWindow(ChatStore(tmp_path), None, speech=sq)
    assert win.store.settings().voice_tts_enabled is True
    win._toggle_tts()
    assert win.store.settings().voice_tts_enabled is False
    assert getattr(sq, "muted") is True  # noqa: B009
    win._toggle_tts()
    assert win.store.settings().voice_tts_enabled is True
    assert getattr(sq, "muted") is False  # noqa: B009
    win._deliver_transcript("Quiet.")
    assert getattr(sq, "muted") is True  # noqa: B009
    win._deliver_transcript("Resume!")
    assert getattr(sq, "muted") is False  # noqa: B009
    task: Future[str] = Future()
    task.set_result("Gear is down.\n[Debug] F-15C")
    win.jobs = [(task, win.active, None)]
    win._poll()
    assert sq.speak_next() == "Gear is down."
    win._close()
    assert sq.muted is True


def test_backseater_slash_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import types  # noqa: PLC0415

    from dcsctl.core.tactical import TacticalSnapshot  # noqa: PLC0415

    assert "Usage:" in (
        slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "where", "") or ""
    )
    monkeypatch.setattr(
        dcs_runtime, "find_install", lambda: types.SimpleNamespace(path=str(tmp_path))
    )
    assert "no clickable" in (
        slash_commands._backseater_slash(tmp_path, "F-15C", "where", "battery") or ""
    )
    sample = 'elements["pnt_404"] = default_3_position_tumb(_("Battery Switch"), 1, 2, 3)\n'
    target = tmp_path / "Mods" / "aircraft" / "FA-18C" / "Cockpit" / "Scripts" / "clickabledata.lua"
    target.parent.mkdir(parents=True)
    target.write_text(sample, encoding="utf-8")
    assert "No 3D switch" in (
        slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "where", "flaps") or ""
    )
    monkeypatch.setattr(
        dcs_runtime, "send_locked_request", lambda _p, line, **_k: (1, {"last": line})
    )
    boxed = slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "where", "battery")
    assert boxed is not None
    assert "pnt_404" in boxed
    assert slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "unhighlight", "") == (
        "Cleared 3D cockpit highlight."
    )
    assert slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "other", "") is None

    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        contacts=(
            TacticalContact(
                name="B1", type_name="MiG-29A", coalition=1, x=18520.0, y=3000.0, z=0.0
            ),
        ),
        airbases=(TacticalAirbase(name="Kutaisi", coalition=2, x=9260.0, y=50.0, z=0.0),),
    )
    monkeypatch.setattr(tactical_adapter, "fetch_tactical_snapshot", lambda _p: snap)
    obs_stub = {"fields": {"self.Position.x": 0.0, "self.Position.z": 0.0, "self.Heading": 0.0}}
    monkeypatch.setattr(flight_observation, "snapshot", lambda _p: obs_stub)
    pic = slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "picture", "")
    assert pic is not None
    assert "Alpha (MiG-29A)" in pic
    div = slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "divert", "")
    assert div is not None
    assert "Kutaisi" in div
    empty_snap = TacticalSnapshot(session="s1", model_time_s=10.0)
    monkeypatch.setattr(tactical_adapter, "fetch_tactical_snapshot", lambda _p: empty_snap)
    assert "No friendly airbases" in (
        slash_commands._backseater_slash(tmp_path, "FA-18C_hornet", "divert", "") or ""
    )


def test_compiled_slate_evaluate_checks_flow() -> None:
    import dcsctl  # noqa: PLC0415

    assert dcsctl.evaluate_checks_flow(
        ["gear > 0.9", "battery == 1"], {"gear": 1.0, "battery": 0}
    ) == [
        True,
        False,
    ]


def test_reply_backseater_dispatch_and_hornet_default_lua_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading  # noqa: PLC0415

    from dcsctl.adapters import dcs_tools  # noqa: PLC0415
    from dcsctl.core.chat import ChatSettings  # noqa: PLC0415

    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    cid = store.new_chat()
    monkeypatch.setattr(
        dcs_tools, "identity", lambda _p: {"aircraft": "FA-18C_hornet", "session": "s1"}
    )
    monkeypatch.setattr(
        dcs_runtime, "send_locked_request", lambda _p, line, **_k: (1, {"last": line})
    )
    assert slash_commands.reply(store, cid, "/unhighlight", threading.Event()) == (
        "Cleared 3D cockpit highlight."
    )

    match_lua = tmp_path / "Mods" / "aircraft" / "FA-18C" / "Input" / "keyboard" / "default.lua"
    other_lua = tmp_path / "Mods" / "aircraft" / "A-10A" / "Input" / "keyboard" / "default.lua"
    match_lua.parent.mkdir(parents=True)
    other_lua.parent.mkdir(parents=True)
    match_lua.write_text("", encoding="utf-8")
    other_lua.write_text("", encoding="utf-8")
    paths = dcs_tools._default_lua_paths(tmp_path, "FA-18C_hornet")
    assert match_lua in paths
    assert other_lua not in paths


def test_greptile_regressions_coach_slash_voice_error_and_diff_removals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import types  # noqa: PLC0415

    from dcsctl.adapters import dcs_tools  # noqa: PLC0415
    from dcsctl.adapters import voice as voice_adapter  # noqa: PLC0415
    from dcsctl.core.control_index import parse_diff_lua_removals  # noqa: PLC0415

    # 1. VoiceController.stop_listening resets state to idle on capture error (#11).
    class BrokenCapture:
        def start(self) -> None:
            pass

        def stop(self) -> bytes:
            raise OSError("mic unplugged")

    ctrl = voice_adapter.VoiceController(capture=BrokenCapture())
    assert ctrl.start_listening() is True
    with pytest.raises(OSError, match="mic unplugged"):
        ctrl.stop_listening()
    assert getattr(ctrl, "state") == "idle"  # noqa: B009

    # 2. parse_diff_lua_removals + load_keybind_map aircraft isolation (#4, #5).
    rem = parse_diff_lua_removals(
        {
            "keyDiffs": {
                "bad": "skip",
                "no_name": {"name": "", "removed": [{"key": "G"}]},
                "bad_item": {"name": "Gear", "removed": ["not-dict", {"key": ""}]},
                "ok": {
                    "name": "Landing Gear Up",
                    "removed": {
                        "1": {"key": "G", "reformers": {"1": "LCtrl"}},
                        "2": {"key": "G", "reformers": ["LCtrl"]},
                    },
                },
            },
            "axisDiffs": "ignore",
        },
        "Keyboard",
    )
    assert rem == {"landing gear up": ("LCtrl+G",)}

    # Isolated Config/Input dirs: F-14B diff must NOT bleed into F-15C; removal drops default key.
    f15_default = tmp_path / "Mods" / "aircraft" / "F-15C" / "Input" / "F-15C" / "keyboard"
    f15_default.mkdir(parents=True)
    (f15_default / "default.lua").write_text(
        "return { keyCommands = { { combos = {{key = 'G'}}, name = _('Landing Gear Up') } } }\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        dcs_runtime, "find_install", lambda: types.SimpleNamespace(path=str(tmp_path))
    )
    for ac_dir, content in (
        (
            "F-15C",
            "return { keyDiffs = { ['d1'] = { name = 'Landing Gear Up', "
            "removed = { [1] = { key = 'G' } }, added = { [1] = { key = 'H' } } }, "
            "['d3'] = { name = 'Unmapped Control', removed = { [1] = { key = 'X' } } } } }\n",
        ),
        (
            "F-14B",
            "return { keyDiffs = { ['d2'] = { name = 'Catapult Salute', "
            "added = { [1] = { key = 'U' } } } } }\n",
        ),
    ):
        d = tmp_path / "Config" / "Input" / ac_dir / "keyboard"
        d.mkdir(parents=True)
        (d / "Keyboard.diff.lua").write_text(content, encoding="utf-8")

    keymap = dcs_tools.load_keybind_map(tmp_path, "F-15C")
    assert keymap["landing gear up"] == ("H",)
    assert "catapult salute" not in keymap
    assert dcs_tools.load_keybind_map(tmp_path, "MiG-29A") == {}

    # 3. /coach start -> next -> force -> complete -> stop (#8).
    monkeypatch.setattr(
        dcs_runtime, "send_locked_request", lambda _p, line, **_k: (1, {"last": line})
    )
    obs = {"fields": {"engine.RPM.right": 0.0, "engine.RPM.left": 0.0}}
    monkeypatch.setattr(flight_observation, "snapshot", lambda _p: obs)
    assert "No active coach" in (
        slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "next") or ""
    )
    assert "No workflow matching" in (
        slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "nonexistent_xyz") or ""
    )
    started = slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "cold_start")
    assert started is not None
    assert "Coach started" in started
    still = slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "next")
    assert still is not None
    assert "Step 1/" in still
    adv = slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "force")
    assert adv is not None
    assert "Verified" in adv
    done = slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "force")
    assert done is not None
    assert "complete" in done
    stopped = slash_commands._backseater_slash(tmp_path, "F-14B", "coach", "stop")
    assert stopped == "Coach session stopped and 3D highlight cleared."


def test_coach_bios_merge_and_session_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import types  # noqa: PLC0415

    from dcsctl.adapters import dcs_tools  # noqa: PLC0415

    monkeypatch.setattr(
        dcs_runtime, "find_install", lambda: types.SimpleNamespace(path=str(tmp_path))
    )
    monkeypatch.setattr(
        dcs_runtime, "send_locked_request", lambda _p, line, **_k: (1, {"last": line})
    )
    obs = {"fields": {"engine.RPM.right": 65.0, "engine.RPM.left": 65.0}}
    monkeypatch.setattr(flight_observation, "snapshot", lambda _p: obs)
    ck1 = (str(tmp_path), "c1")
    ck2 = (str(tmp_path), "c2")
    assert "Coach started" in (
        slash_commands._backseater_slash(
            tmp_path, "FA-18C_hornet", "coach", "cold_start", chat_key=ck1, session="s1"
        )
        or ""
    )
    assert "No active coach" in (
        slash_commands._backseater_slash(
            tmp_path, "FA-18C_hornet", "coach", "next", chat_key=ck2, session="s1"
        )
        or ""
    )
    monkeypatch.setattr(
        dcs_tools, "observe", lambda _p, _k: (_ for _ in ()).throw(DcsctlError("bios off"))
    )
    assert "Step 1/" in (
        slash_commands._backseater_slash(
            tmp_path, "FA-18C_hornet", "coach", "next", chat_key=ck1, session="s1"
        )
        or ""
    )
    monkeypatch.setattr(
        dcs_tools,
        "observe",
        lambda _p, keys: {
            "observed": {k: {"value": 1, "unavailable": False} for k in keys}
            | {"IGNORED": {"unavailable": True}}
        },
    )
    assert "Verified" in (
        slash_commands._backseater_slash(
            tmp_path, "FA-18C_hornet", "coach", "next", chat_key=ck1, session="s1"
        )
        or ""
    )
    assert "Coach session expired" in (
        slash_commands._backseater_slash(
            tmp_path, "F-14B", "coach", "next", chat_key=ck1, session="s2"
        )
        or ""
    )

    # Bounded TTL & 100-entry cap on _coach_sessions.
    slash_commands._coach_sessions.clear()
    slash_commands._coach_sessions[(str(tmp_path), "expired")] = (
        None,
        None,
        "FA-18C_hornet",
        "s1",
        0.0,
    )
    assert "No active coach" in (
        slash_commands._backseater_slash(
            tmp_path,
            "FA-18C_hornet",
            "coach",
            "next",
            chat_key=(str(tmp_path), "expired"),
            session="s1",
        )
        or ""
    )
    slash_commands._coach_sessions[(str(tmp_path), "expired2")] = (
        None,
        None,
        "FA-18C_hornet",
        "s1",
        0.0,
    )
    for idx in range(100):
        slash_commands._coach_sessions[(str(tmp_path), f"fill-{idx}")] = (
            None,
            None,
            "FA-18C_hornet",
            "s1",
            1e15,
        )
    assert "Coach started" in (
        slash_commands._backseater_slash(
            tmp_path,
            "FA-18C_hornet",
            "coach",
            "cold_start",
            chat_key=(str(tmp_path), "newest"),
            session="s1",
        )
        or ""
    )
    assert len(slash_commands._coach_sessions) == 100
    # Restarting an existing key at cap=100 must NOT evict another chat's session.
    assert "Coach started" in (
        slash_commands._backseater_slash(
            tmp_path,
            "FA-18C_hornet",
            "coach",
            "cold_start",
            chat_key=(str(tmp_path), "newest"),
            session="s1",
        )
        or ""
    )
    assert len(slash_commands._coach_sessions) == 100
    slash_commands._coach_sessions.clear()
