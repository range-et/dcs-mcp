# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic installed controls, bounded retrieval and guarded dynamic model proposals."""

import importlib
import json
import math
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from dcsctl.adapters import bios, catalog_actions, native_commands
from dcsctl.adapters import catalog_tools as ct
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.natural_commands import CatalogAction

jsonschema = importlib.import_module("jsonschema")


@pytest.fixture(autouse=True)
def clear_model_caches() -> None:
    ct._client.cache_clear()
    ct._embedder.cache_clear()
    ct._vector.cache_clear()


def bounded(kind: str, minimum: float, maximum: float) -> str:
    return json.dumps({"type": kind, "minimum": minimum, "maximum": maximum})


def test_tool_names_distinguish_fixed_actions_and_schema_is_strict() -> None:
    first = ct.Tool("bios", "RADIO", "action", "Radio ON / Test!", "Radio", fixed="ON")
    second = ct.Tool("bios", "RADIO", "action", "Radio OFF / Test!", "Radio", fixed="OFF")
    assert first.name.startswith("bios_radio_on_test_")
    assert first.name != second.name
    assert first.schema()["parameters"] == {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }
    assert first.proposal({}).value == "ON"
    assert first.proposal("{}").value == "ON"
    with pytest.raises(ValueError, match="Unknown arguments"):
        first.proposal({"value": "OFF"})
    with pytest.raises(ValueError, match="object"):
        first.proposal([])
    with pytest.raises(ValueError, match="unavailable"):
        ct.Tool("native", "A", "bind", "Unavailable", "Panel", unavailable="device").proposal({})


@pytest.mark.parametrize(
    ("kind", "valid", "invalid"),
    [
        ("integer", [-2, 0, 2], [True, 0.5, "1", -3, 3]),
        ("number", [-2, 0.25, 2.0], [True, "1", float("nan"), float("inf"), -3, 3]),
    ],
)
def test_numeric_tool_schema_and_runtime_agree_on_bounds(
    kind: str,
    valid: list[Any],
    invalid: list[Any],
) -> None:
    tool = ct.Tool("bios", "TEST", "set_state", "Test", "System", bounded(kind, -2, 2))
    schema = tool.schema()["parameters"]
    jsonschema.Draft202012Validator.check_schema(schema)
    for value in valid:
        jsonschema.validate({"value": value}, schema)
        assert tool.proposal({"value": value}).value == value
    for value in invalid:
        with pytest.raises(ValueError, match=r"required|limits"):
            tool.proposal({"value": value})
    for arguments in ({}, {"value": 1, "run": True}):
        with pytest.raises(ValueError, match="arguments"):
            tool.proposal(arguments)


def test_string_tool_accepts_only_bounded_printable_single_line() -> None:
    tool = ct.Tool(
        "bios",
        "RADIO",
        "set_string",
        "Text",
        "Radio",
        json.dumps({"type": "string", "minLength": 1, "maxLength": 128}),
    )
    for text in (" ", "123.45", "x" * 128):
        assert tool.proposal({"value": text}).value == text
    for invalid in (None, 1, "", "x" * 129, "é", "line\nline", "\x7f"):
        with pytest.raises(ValueError, match="Single-line"):
            tool.proposal({"value": invalid})


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "lua"},
        {"identifier": "x\nCMD"},
        {"interface": "x" * 101},
        {"label": "x" * 1001},
        {"unknown": True},
    ],
)
def test_catalog_action_schema_rejects_unbounded_or_injected_identity(
    changes: dict[str, Any],
) -> None:
    value = {"source": "native", "identifier": "A", "interface": "bind", "label": "A", **changes}
    with pytest.raises(ValidationError):
        CatalogAction.model_validate(value)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(value, CatalogAction.model_json_schema())


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "dcsctl").mkdir()
    (tmp_path / "dcsctl/status.txt").write_text("synthetic")
    inputs = (
        BiosInput(interface="set_state", max_value=1),
        BiosInput(interface="set_state", max_value=7),
        BiosInput(interface="variable_step", max_value=10),
        BiosInput(interface="fixed_step"),
        BiosInput(interface="action", argument="ON"),
        BiosInput(interface="action", argument="OFF"),
        BiosInput(interface="set_string"),
        BiosInput(interface="unknown"),
        BiosInput(interface="set_state"),
        BiosInput(interface="action"),
    )
    controls = tuple(
        BiosControl(
            identifier=f"ARBITRARY_{index}",
            module="Synthetic",
            category="Radar and Radio",
            description=f"Unrestricted control {index}",
            inputs=(spec,),
            outputs=(),
        )
        for index, spec in enumerate(inputs)
    )
    readonly = BiosControl(
        identifier="READONLY",
        module="Synthetic",
        category="Gauge",
        description="Output",
        inputs=(),
        outputs=(BiosOutput(type="integer", address=0),),
    )
    catalog = BiosCatalog(
        aircraft="F-14B",
        modules=("Synthetic",),
        controls=(*controls, readonly),
        definition_hashes={},
    )
    monkeypatch.setattr(bios, "load_catalog", lambda *_args: catalog)
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_args: [
            native_commands.Binding("A", "Arbitrary Radar", "Radar"),
            native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Flight"),
            native_commands.Binding("B", "Cockpit Device", "Radar", "needs device"),
        ],
    )
    monkeypatch.setattr(
        native_commands,
        "jester_catalogue",
        lambda *_args: [
            native_commands.Binding("10000", "Command", "Jester"),
            native_commands.Binding("10047", "Lase", "Jester"),
        ],
    )
    return tmp_path


def test_inventory_indexes_every_advertised_interface_and_retains_unavailable(
    installed: Path,
) -> None:
    tools = ct.inventory(installed, "F-14B")
    assert len(tools) == 17
    assert {t.source for t in tools} == {"native", "axis", "bios", "jester"}
    assert not any(t.identifier == "READONLY" for t in tools)
    assert {t.identifier for t in tools if t.source == "bios"} == {
        f"ARBITRARY_{n}" for n in range(10)
    }
    assert len([t for t in tools if t.unavailable]) == 4
    assert len([t for t in tools if t.interface == "press"]) == 1
    assert {t.fixed for t in tools if t.interface == "fixed_step"} == {"INC", "DEC"}
    assert {t.fixed for t in tools if t.interface == "action" and not t.unavailable} == {
        "ON",
        "OFF",
    }
    assert (
        json.loads(next(t for t in tools if t.interface == "variable_step").value_schema)["minimum"]
        == -10
    )
    assert (
        json.loads(next(t for t in tools if t.identifier == "10047").value_schema)["minimum"] == 0
    )
    assert (
        json.loads(next(t for t in tools if t.identifier == "10000").value_schema)["minimum"] == -1
    )
    assert len({t.name for t in tools}) == len(tools)


def test_native_only_aircraft_does_not_load_bios_or_jester(
    installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        bios, "load_catalog", MagicMock(side_effect=AssertionError("unexpected BIOS"))
    )
    monkeypatch.setattr(
        native_commands,
        "jester_catalogue",
        MagicMock(side_effect=AssertionError("unexpected Jester")),
    )
    assert len(ct.inventory(installed, "F-15C")) == 3


def test_fc3_native_light_tools_describe_toggle_or_cycle_not_absolute_state(
    installed: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_args: [
            native_commands.Binding("NAV", "Navigation lights", "System"),
            native_commands.Binding("ANTI", "Anti-collision lights", "System"),
            native_commands.Binding("LAND", "Gear Light Near/Far/Off", "System"),
        ],
    )
    assert [tool.label for tool in ct.inventory(installed, "F-15C")] == [
        "Toggle navigation lights",
        "Toggle anti-collision lights",
        "Cycle landing light near/far/off",
    ]


def test_inventory_deduplicates_and_assigns_global_aliases_before_retrieval(
    installed: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bindings = [
        native_commands.Binding(f"RADAR_{index}", "Radar Power", "Sensors") for index in range(20)
    ]
    bindings += [bindings[0], native_commands.Binding("CANOPY", "Canopy", "Cockpit")]
    monkeypatch.setattr(native_commands, "catalogue", lambda *_args: bindings)
    monkeypatch.setattr(ct, "_vector", lambda _text: (1.0, 0.0))
    tools = ct.inventory(installed, "F-15C")
    assert len(tools) == 21
    assert len({tool.name for tool in tools}) == len(tools)
    assert all(tool.name.startswith("native_radar_power_bind_") for tool in tools[:20])
    assert tools[-1].name == "native_canopy_bind"
    assert tools == ct.inventory(installed, "F-15C")
    selected = ct.candidates(tools, "radar power")
    assert len(selected) == 12
    by_identifier = {tool.identifier: tool.name for tool in tools}
    assert all(tool.schema()["name"] == by_identifier[tool.identifier] for tool in selected)
    assert ct.candidates((tools[19],), "radar power")[0].name == tools[19].name


def test_missing_bridge_never_requests_catalogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalogue = MagicMock()
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    assert ct.inventory(tmp_path, "F-15C") == ()
    catalogue.assert_not_called()


def test_cached_discovery_accepts_old_session_but_preserves_unavailable_reason(
    tmp_path: Path,
) -> None:
    assert ct.cached_bindings(tmp_path, "F-15C") == []
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "catalog-F-15C.tsv").write_text(
        "1\told-session\tF-15C\nA\tRadar\tSensors\tdevice required\n"
    )
    assert ct.cached_bindings(tmp_path, "F-15C") == [
        native_commands.Binding("A", "Radar", "Sensors", "device required")
    ]


@pytest.mark.parametrize(
    "data",
    [
        "",
        "x" * 2_000_001,
        "2\told\tF-15C\n",
        "1\told\tF-14B\n",
        "1\told\tF-15C\textra\n",
        "1\told\tF-15C\nA\tRadar\tSensors\n",
        "1\told\tF-15C\ninvalid!\tRadar\tSensors\t\n",
    ],
)
def test_malformed_cached_inventory_is_rejected(tmp_path: Path, data: str) -> None:
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "catalog-F-15C.tsv").write_text(data)
    with pytest.raises(InvalidInputError, match="Invalid cached"):
        ct.cached_bindings(tmp_path, "F-15C")


@pytest.mark.parametrize("error", [OSError("missing"), InvalidInputError("stale")])
def test_native_catalogue_failure_still_preserves_installed_bios_tools(
    installed: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(native_commands, "catalogue", MagicMock(side_effect=error))
    tools = ct.inventory(installed, "P-51D")
    assert tools
    assert {t.source for t in tools} == {"bios"}


def test_local_model_factories_are_cached_and_tool_only(monkeypatch: pytest.MonkeyPatch) -> None:
    constructor = MagicMock()
    importer = MagicMock(return_value=SimpleNamespace(Cactus=constructor))
    monkeypatch.setattr(ct, "importlib", SimpleNamespace(import_module=importer))
    monkeypatch.delenv("CACTUS_TELEMETRY", raising=False)
    assert ct._embedder() is ct._embedder()
    constructor.assert_called_once_with(tools=[], auto_date=False, stateless=True)
    schemas = '[{"name":"test"}]'
    assert ct._client(schemas) is ct._client(schemas)
    assert constructor.call_count == 2
    assert constructor.call_args.kwargs == {
        "tools": [{"name": "test"}],
        "auto_date": False,
        "stateless": True,
    }


@pytest.mark.parametrize(
    "values", [[], [0.0, 0.0], [True, 1], [float("nan")], [float("inf")], ["1"]]
)
def test_invalid_embeddings_are_rejected(
    monkeypatch: pytest.MonkeyPatch, values: list[Any]
) -> None:
    monkeypatch.setattr(ct, "_embedder", lambda: SimpleNamespace(embed=lambda _text: values))
    with pytest.raises(ValueError, match="embedding"):
        ct._vector("request")


def test_embeddings_are_unit_normalized_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    embed = MagicMock(return_value=[3.0, 4.0])
    monkeypatch.setattr(ct, "_embedder", lambda: SimpleNamespace(embed=embed))
    assert ct._vector("request") == (0.6, 0.8)
    assert math.isclose(sum(v * v for v in ct._vector("request")), 1)
    embed.assert_called_once_with("request")


def test_semantic_candidates_find_related_nonliteral_control_and_exclude_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = tuple(
        ct.Tool("native", f"B{i}", "bind", "Radar" if i == 19 else f"Other {i}", "Sensors")
        for i in range(20)
    )
    unavailable = ct.Tool("native", "BLOCKED", "bind", "Radar", "Sensors", unavailable="device")
    monkeypatch.setattr(
        ct,
        "_vector",
        lambda text: (1.0, 0.0) if text in ("find targets", "Radar. Sensors") else (0.0, 1.0),
    )
    result = ct.candidates((*tools, unavailable), "find targets")
    assert len(result) == 1  # The score gap removes unrelated controls before model selection.
    assert result[0].identifier == "B19"
    assert unavailable not in result


@pytest.mark.parametrize("failure", [ImportError("offline"), ValueError("bad embedding")])
def test_lexical_candidates_survive_model_failure(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    tools = (
        ct.Tool("native", "A", "bind", "Gear", "Flight"),
        ct.Tool("native", "B", "bind", "Radar power", "Sensors"),
    )
    monkeypatch.setattr(ct, "_vector", MagicMock(side_effect=failure))
    assert ct.candidates(tools, "please radar power", limit=1) == (tools[1],)


def test_vector_dimension_mismatch_falls_back_to_lexical(monkeypatch: pytest.MonkeyPatch) -> None:
    tool = ct.Tool("native", "A", "bind", "Radar", "Sensors")
    monkeypatch.setattr(ct, "_vector", MagicMock(side_effect=[(1.0,), (1.0, 0.0)]))
    assert ct.candidates((tool,), "Radar") == (tool,)


@pytest.mark.parametrize(
    ("values", "valid"),
    [([1e308, 1e308], True), ([1e-300, 1e-300], True), ([1.7e308, 1.7e308], False)],
)
def test_embedding_norm_handles_finite_outliers_without_zero_vectors(
    monkeypatch: pytest.MonkeyPatch,
    values: list[float],
    valid: bool,
) -> None:
    monkeypatch.setattr(ct, "_embedder", lambda: SimpleNamespace(embed=lambda _text: values))
    if valid:
        vector = ct._vector("extreme")
        assert all(math.isfinite(value) for value in vector)
        assert math.isclose(math.hypot(*vector), 1.0)
    else:
        with pytest.raises(ValueError, match="embedding"):
            ct._vector("extreme")


@pytest.mark.parametrize("semantic", [False, True])
@pytest.mark.parametrize(
    ("query", "desired", "opposite"),
    [
        ("turn radar on", "Radar On/Off", "Radar Display Zoom Out"),
        ("enable autopilot", "Autopilot Engage", "Autopilot Disengage"),
        ("disable autopilot", "Autopilot Disengage", "Autopilot Engage"),
        ("open canopy", "Canopy Open", "Canopy Close"),
        ("retract airbrake", "Airbrake Retract", "Airbrake Extend"),
        ("raise flaps", "Flaps Up", "Flaps Down"),
        ("lower flaps", "Flaps Down", "Flaps Up"),
    ],
)
def test_query_direction_does_not_rank_opposite_or_unrelated_control_first(
    monkeypatch: pytest.MonkeyPatch,
    semantic: bool,
    query: str,
    desired: str,
    opposite: str,
) -> None:
    wanted = ct.Tool("native", "WANTED", "bind", desired, "Flight")
    wrong = ct.Tool("native", "WRONG", "bind", opposite, "Flight")
    if semantic:
        monkeypatch.setattr(ct, "_vector", lambda _text: (1.0, 0.0))
    else:
        monkeypatch.setattr(ct, "_vector", MagicMock(side_effect=ImportError("no model")))
    assert ct.candidates((wrong, wanted), query)[0] == wanted


def test_candidate_ties_remain_bounded_and_empty_catalogues_are_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ct, "_vector", lambda _text: (1.0, 0.0))
    tools = tuple(ct.Tool("native", f"B{i}", "bind", f"Control {i}", "System") for i in range(20))
    assert len(ct.candidates(tools, "please can you")) == 12
    assert ct.candidates((), "radar") == ()


def test_generated_text_schema_matches_single_line_ascii_validation(installed: Path) -> None:
    tool = next(t for t in ct.inventory(installed, "P-51D") if t.interface == "set_string")
    schema = tool.schema()["parameters"]
    for value in ("123.45", "x" * 128):
        jsonschema.validate({"value": value}, schema)
    for value in ("é", "x\ny", "x\n", "x" * 129, ""):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"value": value}, schema)


def test_distinct_control_ids_with_colliding_tool_names_cannot_execute(
    recognition: SimpleNamespace,
) -> None:
    other = ct.Tool("native", "OTHER_RADAR", "bind", recognition.tool.label, "Other panel")
    assert other.name == recognition.tool.name
    recognition.inventory.return_value = (recognition.tool, other)
    assert ct.recognize(recognition.profile, "F-15C", "radar") is None


@pytest.fixture
def recognition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    tool = ct.Tool("native", "RADAR", "bind", "Radar Power", "Sensors")
    inventory = MagicMock(return_value=(tool,))
    monkeypatch.setattr(ct, "inventory", inventory)
    monkeypatch.setattr(ct, "candidates", lambda tools, _text: tools)
    client = MagicMock()
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(ct, "_client", factory)
    result = {
        "success": True,
        "type": "call",
        "confidence": 0.9,
        "validation": {"ungrounded": []},
        "suppressed_calls": [],
        "function_calls": [{"name": tool.name, "arguments": {}}],
    }
    client.complete.return_value = result
    return SimpleNamespace(
        tool=tool,
        inventory=inventory,
        client=client,
        factory=factory,
        result=result,
        profile=tmp_path,
    )


@pytest.mark.parametrize(
    ("confidence", "uncertain"), [(0.1, True), (0.749, True), (0.75, False), (1.0, False)]
)
def test_model_only_proposes_installed_tool_and_keeps_raw_phrase(
    recognition: SimpleNamespace, confidence: float, uncertain: bool
) -> None:
    recognition.result["confidence"] = confidence
    phrase = "Could you bring up the radar?"
    proposal = ct.recognize(recognition.profile, "F-15C", phrase)
    assert proposal == (recognition.tool.proposal({}), uncertain)
    recognition.client.complete.assert_called_once_with(phrase)
    recognition.client.run.assert_not_called()
    assert json.loads(recognition.factory.call_args.args[0]) == [recognition.tool.schema()]


@pytest.mark.parametrize(
    "update",
    [
        {"success": False},
        {"success": 1},
        {"type": "text"},
        *[{"confidence": v} for v in (None, True, "1", 0.09, 1.1, float("nan"), float("inf"))],
        {"suppressed_calls": [{}]},
        {"validation": []},
        {"validation": {"negation": True}},
        {"function_calls": None},
        {"function_calls": []},
        {"function_calls": [None]},
        {"function_calls": [{"name": "not_installed", "arguments": {}}]},
    ],
)
def test_bad_model_outputs_never_become_catalogue_actions(
    recognition: SimpleNamespace, update: dict[str, Any]
) -> None:
    recognition.result.update(update)
    assert ct.recognize(recognition.profile, "F-15C", "radar") is None


def test_multiple_valid_calls_and_duplicate_selected_identities_are_rejected(
    recognition: SimpleNamespace,
) -> None:
    recognition.result["function_calls"] *= 2
    assert ct.recognize(recognition.profile, "F-15C", "radar") is None
    recognition.result["function_calls"] = recognition.result["function_calls"][:1]
    recognition.inventory.return_value = (recognition.tool, recognition.tool)
    assert ct.recognize(recognition.profile, "F-15C", "radar") is None


def test_empty_catalogue_and_nondictionary_reply_are_no_action(
    recognition: SimpleNamespace,
) -> None:
    recognition.inventory.return_value = ()
    assert ct.recognize(recognition.profile, "F-15C", "radar") is None
    recognition.client.complete.assert_not_called()
    recognition.inventory.return_value = (recognition.tool,)
    recognition.client.complete.return_value = "not a tool"
    assert ct.recognize(recognition.profile, "F-15C", "radar") is None


@pytest.mark.parametrize(
    ("source", "interface", "schema", "value"),
    [
        ("native", "bind", "", None),
        ("axis", "axis", bounded("number", -1, 1), -0.25),
        ("jester", "jester", bounded("number", -1, 1), 0.5),
        ("bios", "set_state", bounded("integer", 0, 7), 3),
    ],
)
def test_dispatch_revalidates_then_passes_original_profile_session_and_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    source: Any,
    interface: str,
    schema: str,
    value: Any,
) -> None:
    tool = ct.Tool(source, "CONTROL", interface, "Control", "Panel", schema)
    action = tool.proposal({"value": value} if schema else {})
    inventory = MagicMock(return_value=(tool,))
    monkeypatch.setattr(ct, "inventory", inventory)
    native, axis, jester = (
        MagicMock(return_value="native"),
        MagicMock(return_value="axis"),
        MagicMock(return_value="jester"),
    )
    bios_execute = MagicMock(return_value={"verification": "position only"})
    monkeypatch.setattr(native_commands, "execute", native)
    monkeypatch.setattr(native_commands, "execute_axis", axis)
    monkeypatch.setattr(native_commands, "execute_jester", jester)
    monkeypatch.setattr(catalog_actions, "execute", bios_execute)
    stop = threading.Event()
    reply = ct.execute(tmp_path, "F-14B", action, stop, "session-original")
    inventory.assert_called_once_with(tmp_path, "F-14B")
    selected = {"native": native, "axis": axis, "jester": jester, "bios": bios_execute}[source]
    args: tuple[Any, ...] = (tmp_path, "F-14B", "CONTROL")
    if source == "bios":
        args += ("set_state", value)
    elif source in ("axis", "jester"):
        args += (value,)
    selected.assert_called_once_with(*args, True, stop, expected_session="session-original")
    assert "position only" in reply if source == "bios" else reply == source
    for other in (native, axis, jester, bios_execute):
        if other is not selected:
            other.assert_not_called()


@pytest.mark.parametrize("change", ["removed", "duplicate", "unavailable", "fixed_value"])
def test_catalogue_changes_cannot_dispatch_stale_model_proposal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    tool = ct.Tool("bios", "RADIO", "action", "Radio toggle", "Radio", fixed="TOGGLE")
    action = tool.proposal({})
    replacement = ct.Tool(
        "bios",
        "RADIO",
        "action",
        "Radio toggle",
        "Radio",
        fixed="ON" if change == "fixed_value" else "TOGGLE",
        unavailable="device" if change == "unavailable" else "",
    )
    tools = () if change == "removed" else (tool, tool) if change == "duplicate" else (replacement,)
    monkeypatch.setattr(ct, "inventory", lambda *_args: tools)
    executor = MagicMock()
    monkeypatch.setattr(catalog_actions, "execute", executor)
    with pytest.raises((ValueError, InvalidInputError)):
        ct.execute(tmp_path, "P-51D", action, threading.Event(), "one")
    executor.assert_not_called()
