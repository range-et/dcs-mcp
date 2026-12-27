# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for merged control+keybind index, offline discovery, semantic guard, and throttle."""

import json
import math
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from dcsctl.adapters import catalog_tools, dcs_runtime, dcs_tools, native_commands
from dcsctl.core.chat import ChatSettings
from dcsctl.core.control_index import (
    ControlEntry,
    expand_query_tokens,
    format_combo,
    parse_default_lua_bindings,
    parse_default_lua_line,
    parse_diff_lua_bindings,
    search_entries,
)
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.natural_commands import CatalogAction
from dcsctl.core.semantic_guard import (
    check_command_semantics,
    evaluate_repeat_guard,
    is_question_or_negated_action,
    resolve_toggle_decision,
    throttle_percent_to_axis,
)


def test_control_index_parsing_and_scoring() -> None:
    assert format_combo("U", ("LShift",), "Keyboard") == "LShift+U"
    assert format_combo("JOY_BTN5", (), "TX16S") == "TX16S: JOY_BTN5"
    assert format_combo("", ("LCtrl",), "Keyboard") == ""

    line = (
        "{combos = {{key = 'L', reformers = {'RCtrl'}}}, down = iCommandPlaneLightsOnOff, "
        "name = _('Navigation lights'), category = _('Systems')},"
    )
    assert parse_default_lua_line(line) == ("navigation lights", ("RCtrl+L",))
    assert parse_default_lua_line("-- comment") == ("", ())
    assert parse_default_lua_line("not a binding line") == ("", ())

    salute_line = (
        "{combos = {{key = 'U', reformers = {'LShift'}}}, "
        "down = 3001, name = _('Catapult Salute')},"
    )
    defaults = parse_default_lua_bindings("\n".join([line, salute_line]))
    assert defaults["navigation lights"] == ("RCtrl+L",)
    assert defaults["catapult salute"] == ("LShift+U",)

    diff_table = {
        "keyDiffs": {
            "d1": {
                "name": "Navigation lights",
                "added": {1: {"key": "N", "reformers": {1: "LAlt"}}},
            },
            "d2": {
                "name": "Catapult Salute",
                "added": [{"key": "JOY_BTN2", "reformers": []}],
            },
        }
    }
    added_kb = parse_diff_lua_bindings(diff_table, "Keyboard")
    assert added_kb["navigation lights"] == ("LAlt+N",)
    added_joy = parse_diff_lua_bindings(diff_table, "TX16S")
    assert added_joy["catapult salute"] == ("TX16S: JOY_BTN2",)

    primary, expanded = expand_query_tokens("nav salute startup")
    all_tokens = set(primary) | set(expanded)
    assert {"nav", "salute", "startup"}.issubset(all_tokens)
    p_brk, e_brk = expand_query_tokens("brake lock")
    assert "break" in p_brk
    assert "brake" not in p_brk
    assert "cancel" in e_brk
    _, e_pwr = expand_query_tokens("main power")
    assert "pwr" in e_pwr
    _, e_nav = expand_query_tokens("navigation lights")
    assert "pos" in e_nav
    _, e_lock = expand_query_tokens("lock him up")
    assert {"tdc", "designator", "tms", "depress"}.issubset(e_lock)

    entries = (
        ControlEntry(
            aircraft="F-14B",
            control_id="c1",
            source="native",
            identifier="d1",
            interface="bind",
            label="Navigation lights",
            category="Systems",
            bindings=("LAlt+N",),
        ),
        ControlEntry(
            aircraft="F-14B",
            control_id="c2",
            source="native",
            identifier="d2",
            interface="bind",
            label="Unbound Switch",
            category="Systems",
            bindings=(),
        ),
    )
    assert entries[0].score({"navigation"}, {"lights"}) > entries[1].score(
        {"navigation"}, {"lights"}
    )
    assert len(search_entries(entries, "nav lights", only_bound=True)) == 1
    assert len(search_entries(entries, "")) == 2
    assert len(search_entries(entries, "nonexistent_xyz")) == 0


def test_semantic_guard_and_throttle_percent() -> None:
    assert throttle_percent_to_axis(0.0) == pytest.approx(1.0)
    assert throttle_percent_to_axis(50.0) == pytest.approx(0.0)
    assert throttle_percent_to_axis(70.0) == pytest.approx(-0.4)
    assert throttle_percent_to_axis(100.0) == pytest.approx(-1.0)
    for bad in (-1.0, 101.0, math.nan, math.inf):
        with pytest.raises(ValueError, match=r"percent|range|finite"):
            throttle_percent_to_axis(bad)
    with pytest.raises(ValueError, match="boolean"):
        throttle_percent_to_axis(True)

    assert is_question_or_negated_action("What keybind is landing gear?") == "question"
    assert is_question_or_negated_action("don't lower the gear") == "negated"
    assert is_question_or_negated_action("nav lights on") == ""

    # Rejects questions, negations (including before destructive), and conflicting modes (#52).
    assert check_command_semantics("how do I lower flaps?", "Flaps Down", "bind")
    assert check_command_semantics("do not retract gear", "Landing Gear Up", "bind")
    assert (
        check_command_semantics("don't eject", "Eject (3 times)", "bind") == "question_or_negated"
    )
    assert (
        check_command_semantics("how do I eject?", "Eject (3 times)", "bind")
        == "question_or_negated"
    )
    assert check_command_semantics("flaps copmbat", "Flaps Up", "bind")
    assert check_command_semantics("gear up", "Landing Gear Down", "bind")

    # Blocks unintended main electrical power / battery / generator switches on non-power
    # commands (including Whisper ASR garbles like "Avadice and lights"), while allowing
    # explicit electrical/battery/main-power/cold-start requests across all aircraft.
    assert (
        check_command_semantics(
            "turn on Avadice and lights and check status",
            "Electric Power Switch",
            "bind",
            None,
            "Su-33",
        )
        == "electrical_power_mismatch"
    )
    assert (
        check_command_semantics(
            "turn on navigation lights", "Battery Switch", "set_state", 1, "FA-18C_hornet"
        )
        == "electrical_power_mismatch"
    )
    assert (
        check_command_semantics(
            "turn on navigation lights", "MAIN PWR Switch", "set_state", 1, "F-16C_50"
        )
        == "electrical_power_mismatch"
    )
    assert (
        check_command_semantics(
            "turn on electric power", "Electric Power Switch", "bind", None, "Su-33"
        )
        == ""
    )
    assert (
        check_command_semantics("main power", "MAIN PWR Switch", "set_state", 1, "F-16C_50") == ""
    )
    assert (
        check_command_semantics("battery on", "Battery Switch", "set_state", 1, "FA-18C_hornet")
        == ""
    )

    # Allows matching modes and toggle-only controls (#52).
    assert check_command_semantics("flaps up", "Flaps Up", "bind") == ""
    assert check_command_semantics("nav lights on", "Toggle navigation lights", "bind") == ""
    allowed, note = resolve_toggle_decision("nav lights on", "Navigation lights", None)
    assert allowed
    assert "toggle" in note.lower()
    already, _ = resolve_toggle_decision("nav lights on", "Navigation lights", 1)
    assert not already
    toggling, _ = resolve_toggle_decision("nav lights off", "Navigation lights", 1)
    assert toggling
    neutral, neutral_note = resolve_toggle_decision("toggle lights", "Navigation lights", None)
    assert neutral
    assert neutral_note == ""


def test_repeat_call_guard_semantics() -> None:
    # Repeat-call guard: eject x3; jettison, fire ext, cutoff, and weapon release (Fox 1/2/3,
    # rifle, magnum, bruiser, pickle, guns) x2; hard-blocks cross-mismatches & hallucinations.
    for text, label in (
        ("eject", "Eject (3 times)"),
        ("eject eject", "Eject (3 times)"),
        ("jettison stores", "Emergency Jettison"),
        ("fire extinguisher", "Fire Extinguisher"),
        ("cut engine", "Throttle - OFF"),
        ("fox 1", "Weapon Release Button"),
        ("fox 2", "WPN REL Button - Depress"),
        ("fox 2, fox 3", "WPN REL Button - Depress"),
        ("rifle", "Weapon Release"),
        ("fire missile", "Weapon Fire"),
    ):
        assert evaluate_repeat_guard(text, label)[0] == "repeat_required"
    for text, label in (
        ("eject, eject, eject", "Eject (3 times)"),
        ("bail out, bail out, bail out", ""),
        ("jettison, jettison", "Emergency Jettison"),
        ("fire ext, fire ext", "Fire Extinguisher"),
        ("cut engine, cut engine", "Throttle - OFF"),
        ("fox 1, fox 1", "Weapon Release Button"),
        ("fox two, fox to", "WPN REL Button - Depress"),
        ("fox 3, fox 3", "Weapon Release Button"),
        ("rifle, rifle", "Weapon Release"),
        ("pickle, pickle", "Store Release"),
        ("guns, guns", "Gun fire"),
        ("fire missile, fire missile", "Weapon Fire"),
    ):
        assert evaluate_repeat_guard(text, label) == ("satisfied", "")
    assert evaluate_repeat_guard("turn on nav lights", "Eject (3 times)") == (
        "mismatch",
        "destructive_command_blocked",
    )
    assert evaluate_repeat_guard("turn on nav lights", "Weapon Release Button") == (
        "mismatch",
        "weapon_release_blocked",
    )
    assert evaluate_repeat_guard("fox 2, fox 2", "Eject (3 times)") == (
        "mismatch",
        "destructive_command_blocked",
    )
    assert evaluate_repeat_guard("arm ejection seat", "Toggle Arm Ejection Seat") == ("none", "")
    assert check_command_semantics("eject", "Eject (3 times)", "bind") == "repeat_call_required"
    assert check_command_semantics("eject, eject, eject", "Eject (3 times)", "bind") == ""
    assert (
        check_command_semantics("fox 2", "WPN REL Button - Depress", "bind")
        == "repeat_call_required"
    )
    assert check_command_semantics("fox 2, fox 2", "WPN REL Button - Depress", "bind") == ""


def test_offline_inventory_keybinds_dump_and_execute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_dir = tmp_path / "SavedGamesDCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl/catalog-F-15C.tsv").write_text(
        "1\ts1\tF-15C\n"
        "d175\tNavigation lights\tSystems\t\tRCtrl+L\n"
        "d83\tEject (3 times)\tEmergency\t\tLCtrl+E\n"
        "axis_2004\tThrottle Both\tAxis Commands\t\t\n",
        encoding="utf-8",
    )
    diff_dir = dcs_dir / "Config/Input/F-15C/joystick"
    diff_dir.mkdir(parents=True)
    (diff_dir / "Radiomaster TX16S Joystick {1234}.diff.lua").write_text(
        'local diff = { ["keyDiffs"] = { ["d175"] = { ["name"] = "Navigation lights", '
        '["added"] = { [1] = { ["key"] = "JOY_BTN1" } } } } }\nreturn diff\n',
        encoding="utf-8",
    )
    install = tmp_path / "DCSWorld"
    kb_dir = install / "Mods/aircraft/F-15C/Input/F-15C/keyboard"
    kb_dir.mkdir(parents=True)
    gear_line = (
        "{combos = {{key = 'G'}}, down = 68, name = _('Landing Gear Up/Down'), "
        "category = _('Systems')},\n"
    )
    (kb_dir / "default.lua").write_text(gear_line, encoding="utf-8")
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: SimpleNamespace(path=str(install)))

    assert dcs_tools.normalize_aircraft("f-14") == "F-14B"
    assert dcs_tools.normalize_aircraft("f15") == "F-15C"
    ctx = dcs_tools.resolve_aircraft(dcs_dir, "")
    assert ctx["aircraft"] == "F-15C"
    assert ctx["session"] == "offline"

    found = dcs_tools.search_bindings(dcs_dir, "nav lights", "F-15C")
    assert found["aircraft"] == "F-15C"
    assert found["matched"] >= 1
    nav = found["controls"][0]
    assert "RCtrl+L" in nav["bindings"]
    assert any("JOY_BTN1" in b for b in nav["bindings"])

    listed = dcs_tools.list_commands(dcs_dir, "nav", 0, "F-15C")
    assert listed["session"] == "offline"
    assert listed["total"] == 1
    assert "RCtrl+L" in listed["commands"][0]["bindings"]

    out_file = tmp_path / "f15_dump.json"
    dumped = dcs_tools.dump_controls(dcs_dir, "F-15C", out_file)
    assert dumped["total"] >= 2
    assert dumped["bound_total"] >= 1
    assert json.loads(out_file.read_text(encoding="utf-8"))["aircraft"] == "F-15C"

    (dcs_dir / "dcsctl/status.txt").write_text(
        "protocol=1\naircraft=F-15C\nsession=live1\n", encoding="utf-8"
    )
    settings = ChatSettings(dcs_dir=str(dcs_dir), cockpit_commands=True)
    sent_actions: list[CatalogAction] = []

    def fake_exec(_p: Path, _ac: str, action: CatalogAction, *_a: object, **_kw: object) -> str:
        sent_actions.append(action)
        return "Dispatched"

    monkeypatch.setattr(catalog_tools, "execute", fake_exec)
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_a: catalog_tools.cached_bindings(dcs_dir, "F-15C"),
    )
    tools = dcs_tools.commands(dcs_dir, "F-15C")
    nav_tool = next(t for t in tools if "navigation lights" in t.label.lower())
    thr_tool = next(t for t in tools if t.label == "Throttle Both")

    with pytest.raises(InvalidInputError, match="question"):
        dcs_tools.execute(
            settings,
            dcs_tools.command_id(nav_tool),
            None,
            "F-15C",
            "live1",
            threading.Event(),
            user_text="what key is nav lights?",
        )

    res_nav = dcs_tools.execute(
        settings,
        dcs_tools.command_id(nav_tool),
        None,
        "F-15C",
        "live1",
        threading.Event(),
        user_text="nav lights on",
    )
    assert "[Keybind:" in res_nav
    assert "RCtrl+L" in res_nav

    res_thr = dcs_tools.execute(
        settings,
        dcs_tools.command_id(thr_tool),
        "70%",
        "F-15C",
        "live1",
        threading.Event(),
    )
    assert "Dispatched" in res_thr
    assert sent_actions[-1].value == pytest.approx(-0.4)


def test_eager_mode_blocks_negated_and_hallucinated_destructive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_dir = tmp_path / "SavedGamesDCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl/catalog-F-15C.tsv").write_text(
        "1\ts1\tF-15C\nd83\tEject (3 times)\tEmergency\t\tLCtrl+E\n",
        encoding="utf-8",
    )
    (dcs_dir / "dcsctl/status.txt").write_text(
        "protocol=1\naircraft=F-15C\nsession=live1\n", encoding="utf-8"
    )
    monkeypatch.setattr(catalog_tools, "execute", lambda *_a, **_kw: "Dispatched")
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_a: catalog_tools.cached_bindings(dcs_dir, "F-15C"),
    )
    ej_tool = dcs_tools.commands(dcs_dir, "F-15C")[0]
    eager = ChatSettings(dcs_dir=str(dcs_dir), cockpit_commands=True, confirm_destructive=False)
    with pytest.raises(InvalidInputError, match="question_or_negated"):
        dcs_tools.execute(
            eager,
            dcs_tools.command_id(ej_tool),
            None,
            "F-15C",
            "live1",
            threading.Event(),
            user_text="don't eject",
        )
    with pytest.raises(InvalidInputError, match="destructive_command_blocked"):
        dcs_tools.execute(
            eager,
            dcs_tools.command_id(ej_tool),
            None,
            "F-15C",
            "live1",
            threading.Event(),
            user_text="turn on nav lights",
        )
    repeat_mode = ChatSettings(
        dcs_dir=str(dcs_dir), cockpit_commands=True, confirm_destructive=True
    )
    with pytest.raises(InvalidInputError, match="Repeat call required"):
        dcs_tools.execute(
            repeat_mode,
            dcs_tools.command_id(ej_tool),
            None,
            "F-15C",
            "live1",
            threading.Event(),
            user_text="eject",
        )
    res_rep = dcs_tools.execute(
        repeat_mode,
        dcs_tools.command_id(ej_tool),
        None,
        "F-15C",
        "live1",
        threading.Event(),
        user_text="eject, eject, eject",
    )
    assert "Dispatched" in res_rep

    res_ej = dcs_tools.execute(
        eager,
        dcs_tools.command_id(ej_tool),
        None,
        "F-15C",
        "live1",
        threading.Event(),
        user_text="eject",
    )
    assert "Dispatched" in res_ej

    # Repeat-call guard: Fire Warning/Extinguisher Light Switch - RELEASE must be
    # hard-blocked on weapon release ('fox 2, fox 2') across all aircraft (Hornet catch).
    assert evaluate_repeat_guard(
        "fox 2, fox 2",
        "Left Engine/AMAD Fire Warning/Extinguisher Light Switch - RELEASE",
    ) == ("mismatch", "destructive_command_blocked")
    assert evaluate_repeat_guard(
        "fire ext, fire ext",
        "Left Engine/AMAD Fire Warning/Extinguisher Light Switch - RELEASE",
    ) == ("satisfied", "")
    assert evaluate_repeat_guard(
        "fox 2, fox 2",
        "Gun Trigger - SECOND DETENT (Press to shoot)",
    ) == ("satisfied", "")
    assert evaluate_repeat_guard(
        "fox 2, fox 2",
        "Weapon Release Button",
    ) == ("satisfied", "")

    # L5: dcs_tools.execute forwards aircraft to check_command_semantics for non-radar lock block
    (dcs_dir / "dcsctl/catalog-A-4E-C.tsv").write_text(
        "1\ts1\tA-4E-C\nd99\tTarget Lock\tSensors\t\tEnter\n",
        encoding="utf-8",
    )
    (dcs_dir / "dcsctl/status.txt").write_text(
        "protocol=1\naircraft=A-4E-C\nsession=live2\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_a: catalog_tools.cached_bindings(dcs_dir, "A-4E-C"),
    )
    lock_tool = dcs_tools.commands(dcs_dir, "A-4E-C")[0]
    with pytest.raises(InvalidInputError, match="non_radar_aircraft_lock_blocked"):
        dcs_tools.execute(
            eager,
            dcs_tools.command_id(lock_tool),
            None,
            "A-4E-C",
            "live2",
            threading.Event(),
            user_text="lock him up",
        )
