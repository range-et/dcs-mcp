# SPDX-License-Identifier: GPL-3.0-or-later
"""Local semantic requests, strict schemas and aircraft dispatch; no simulator side effects."""

import importlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from dcsctl.adapters import (
    catalog_actions,
    cloud_commands,
    command_chat,
    native_commands,
    needle_commands,
)
from dcsctl.adapters import command_routing as nc
from dcsctl.adapters import module_commands as mc
from dcsctl.core.chat import ChatSettings
from dcsctl.core.natural_commands import (
    MODELS,
    Airbrake,
    Browse,
    Flaps,
    Gear,
    Lights,
    Throttle,
    UncertainIntentError,
)

jsonschema = importlib.import_module("jsonschema")


@pytest.mark.parametrize(
    ("model", "valid", "invalid"),
    [
        (Lights, {"kind": "unspecified", "state": "on"}, {"kind": "all", "state": "on"}),
        (Throttle, {"setting": "maximum"}, {"setting": "100%"}),
        (Airbrake, {"state": "extend"}, {"state": "toggle"}),
        (Flaps, {"position": "landing"}, {"position": "half"}),
        (Gear, {"state": "up"}, {"state": True}),
        (Browse, {"query": "gear"}, {"query": "x" * 161}),
    ],
)
def test_semantic_schema_matches_strict_model(
    model: Any,
    valid: dict[str, Any],
    invalid: dict[str, Any],
) -> None:
    schema = model.model_json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    assert model.model_validate(valid).model_dump() == valid
    jsonschema.validate(valid, schema)
    for data in (invalid, {}, {**valid, "execute": True}):
        with pytest.raises(ValidationError):
            model.model_validate(data)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(data, schema)


def model_reply(**changes: Any) -> dict[str, Any]:
    return {
        "type": "call",
        "success": True,
        "confidence": 0.9,
        "suppressed_calls": [],
        "validation": {"ungrounded": [], "negation": False},
        "function_calls": [
            {"name": "set_lights", "arguments": {"kind": "navigation", "state": "on"}}
        ],
        **changes,
    }


@pytest.mark.parametrize("encoded", [False, True])
def test_recognition_forwards_actual_phrase_and_only_returns_typed_proposal(
    monkeypatch: pytest.MonkeyPatch,
    encoded: bool,
) -> None:
    reply = model_reply(confidence=0.75)
    if encoded:
        reply["function_calls"][0]["arguments"] = json.dumps(
            reply["function_calls"][0]["arguments"]
        )
    client = MagicMock()
    client.complete.return_value = reply
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(needle_commands, "_client", factory)
    phrase = "Could you switch the navigation lights on, please?"
    assert needle_commands.recognize("F-15C", phrase) == Lights(kind="navigation", state="on")
    factory.assert_called_once_with("F-15C")
    client.complete.assert_called_once_with(phrase)
    client.run.assert_not_called()


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        "text",
        model_reply(success=False),
        model_reply(success=1),
        *[
            model_reply(confidence=value)
            for value in (None, True, "0.9", 0.74, 1.01, float("nan"), float("inf"))
        ],
        model_reply(suppressed_calls=[{}]),
        model_reply(validation=[]),
        model_reply(validation={"ungrounded": ["state"]}),
        model_reply(validation={"negation": True}),
        model_reply(type="text"),
        model_reply(function_calls={}),
        model_reply(function_calls=[{}, {}]),
        model_reply(function_calls=model_reply()["function_calls"] * 2),
        model_reply(function_calls=[None]),
        model_reply(function_calls=[{"name": "unknown"}]),
        model_reply(function_calls=[{"name": "set_lights", "arguments": "{"}]),
        model_reply(
            function_calls=[
                {
                    "name": "set_lights",
                    "arguments": {"kind": "navigation", "state": "on", "execute": True},
                }
            ]
        ),
        model_reply(function_calls=[{"name": "set_lights", "arguments": None}]),
    ],
)
def test_invalid_or_uncertain_model_output_never_becomes_a_proposal(
    monkeypatch: pytest.MonkeyPatch,
    bad: Any,
) -> None:
    monkeypatch.setattr(
        needle_commands, "_client", lambda _aircraft: SimpleNamespace(complete=lambda _text: bad)
    )
    with pytest.raises((ValueError, ValidationError)):
        needle_commands.recognize("F-15C", "lights on")


def test_empty_model_call_is_no_action(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        needle_commands,
        "_client",
        lambda _aircraft: SimpleNamespace(complete=lambda _text: model_reply(function_calls=[])),
    )
    assert needle_commands.recognize("F-15C", "hello") is None


def test_local_client_has_schema_tools_and_never_executes_model_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    needle_commands._client.cache_clear()
    constructor = MagicMock()
    importer = MagicMock(return_value=SimpleNamespace(Cactus=constructor))
    monkeypatch.setattr(needle_commands, "importlib", SimpleNamespace(import_module=importer))
    monkeypatch.delenv("CACTUS_TELEMETRY", raising=False)
    first = needle_commands._client("F-15C")
    assert needle_commands._client("F-15C") is first
    constructor.assert_called_once()
    importer.assert_called_once_with("cactus")
    kwargs = constructor.call_args.kwargs
    assert kwargs["auto_date"] is False
    assert kwargs["stateless"] is True
    assert "F-15C" in kwargs["system"]
    tools = kwargs["tools"]
    assert {tool["name"] for tool in tools} == set(MODELS)
    for tool in tools:
        assert tool["parameters"] == MODELS[tool["name"]].model_json_schema()
        assert "execute" not in tool
    needle_commands._client.cache_clear()


@pytest.fixture
def dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(nc, "recognize_common", lambda _text: None)
    settings = ChatSettings(
        dcs_dir=str(tmp_path), router="needle", allow_commands=True, allow_gear=True
    )
    status = MagicMock(return_value={"aircraft": "F-15C", "session": "one"})
    recognize = MagicMock(return_value=Lights(kind="unspecified", state="on"))
    native = MagicMock(return_value="native sent/unverified")
    axis = MagicMock(return_value="axis sent/unverified")
    bios = MagicMock(return_value={"verification": "control position unconfirmed"})
    gear = MagicMock(return_value={"reason": "verified position", "confirmed": True})
    listing = MagicMock(return_value="installed controls")
    catalogue = MagicMock(return_value=[])
    monkeypatch.setattr(nc, "bridge_status", status)
    monkeypatch.setattr(needle_commands, "recognize", recognize)
    monkeypatch.setattr(mc, "live_session", MagicMock(return_value="one"))
    monkeypatch.setattr(native_commands, "execute", native)
    monkeypatch.setattr(native_commands, "execute_axis", axis)
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    monkeypatch.setattr(catalog_actions, "execute", bios)
    monkeypatch.setattr(mc, "set_gear", gear)
    monkeypatch.setattr(command_chat, "listing", listing)
    return SimpleNamespace(
        settings=settings,
        profile=tmp_path,
        stop=threading.Event(),
        status=status,
        recognize=recognize,
        native=native,
        axis=axis,
        bios=bios,
        gear=gear,
        listing=listing,
        catalogue=catalogue,
    )


@pytest.mark.parametrize("text", ["what are landing lights?", "hello", "don't tell me a joke"])
def test_nonaction_fallback_does_not_dispatch(dispatch: SimpleNamespace, text: str) -> None:
    dispatch.recognize.return_value = None
    assert nc.reply(dispatch.settings, text, dispatch.stop) is None
    dispatch.native.assert_not_called()
    dispatch.bios.assert_not_called()
    dispatch.axis.assert_not_called()


def test_no_profile_skips_recognition(dispatch: SimpleNamespace) -> None:
    assert nc.reply(ChatSettings(), "lights on", dispatch.stop) is None
    dispatch.recognize.assert_not_called()


@pytest.mark.parametrize("text", ["don't lower gear", "flaps down if slow", "never lights on"])
def test_conditional_or_negated_command_is_local_no_action(
    dispatch: SimpleNamespace, text: str
) -> None:
    assert "No command sent" in str(nc.reply(dispatch.settings, text, dispatch.stop))
    dispatch.recognize.assert_not_called()


@pytest.mark.parametrize("text", ["lights on", "hello"])
def test_unsupported_aircraft_has_local_guidance_only_for_control_topics(
    dispatch: SimpleNamespace, text: str
) -> None:
    dispatch.status.return_value = {"aircraft": "Other", "session": "one"}
    reply = nc.reply(dispatch.settings, text, dispatch.stop)
    assert (reply is not None) is (text == "lights on")
    dispatch.recognize.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [None, ImportError("missing Needle"), ValueError("uncertain"), OSError("model failed")],
)
@pytest.mark.parametrize("text", ["lights on", "hello"])
def test_model_failure_or_no_action_keeps_control_requests_local(
    dispatch: SimpleNamespace, failure: Exception | None, text: str
) -> None:
    dispatch.recognize.return_value = None
    dispatch.recognize.side_effect = failure
    reply = nc.reply(dispatch.settings, text, dispatch.stop)
    if text == "lights on":
        assert "No command sent" in str(reply)
    else:
        assert reply is None
    dispatch.native.assert_not_called()
    dispatch.bios.assert_not_called()
    dispatch.axis.assert_not_called()


def test_cancellation_after_inference_prevents_dispatch(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.side_effect = lambda *_args: (dispatch.stop.set(), Gear(state="down"))[1]
    with pytest.raises(InterruptedError):
        nc.reply(dispatch.settings, "lower the undercarriage", dispatch.stop)
    dispatch.gear.assert_not_called()


def test_browse_has_no_execution_permission_requirement(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.return_value = Browse(query="gear")
    settings = dispatch.settings.model_copy(update={"allow_commands": False, "allow_gear": False})
    assert nc.reply(settings, "commads gear", dispatch.stop) == "installed controls"
    dispatch.listing.assert_called_once_with(dispatch.profile, "F-15C", "gear")
    dispatch.native.assert_not_called()


def test_gear_keeps_separate_permission_and_bound_session(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.return_value = Gear(state="down")
    settings = dispatch.settings.model_copy(update={"allow_gear": False})
    assert "Proposal only" in str(nc.reply(settings, "lower the wheels please", dispatch.stop))
    dispatch.gear.assert_not_called()
    assert "confirmed=True" in str(
        nc.reply(dispatch.settings, "lower the wheels please", dispatch.stop)
    )
    dispatch.gear.assert_called_once_with(
        dispatch.profile, "down", True, dispatch.stop, expected_session="one", aircraft="F-15C"
    )


def test_session_change_during_gear_recognition_does_not_send(
    dispatch: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispatch.recognize.return_value = Gear(state="down")
    monkeypatch.setattr(mc, "live_session", lambda *_args: "two")
    assert "session changed" in str(nc.reply(dispatch.settings, "gear down", dispatch.stop))
    dispatch.gear.assert_not_called()


def test_nonfc3_gear_is_not_guessed(dispatch: SimpleNamespace) -> None:
    dispatch.status.return_value = {"aircraft": "P-51D", "session": "one"}
    dispatch.recognize.return_value = Gear(state="down")
    assert "No command sent" in str(nc.reply(dispatch.settings, "gear down", dispatch.stop))
    dispatch.gear.assert_not_called()


def test_other_commands_require_opt_in(dispatch: SimpleNamespace) -> None:
    settings = dispatch.settings.model_copy(update={"allow_commands": False})
    assert "Enable cockpit commands" in str(nc.reply(settings, "lights on", dispatch.stop))
    dispatch.bios.assert_not_called()


@pytest.mark.parametrize(
    ("intent", "name"),
    [
        (Airbrake(state="extend"), "Airbrake On"),
        (Airbrake(state="retract"), "Airbrake Off"),
        (Flaps(position="up"), "Flaps Up"),
        (Flaps(position="landing"), "Flaps Landing Position"),
    ],
)
def test_airbrake_and_flaps_resolve_exact_installed_binding(
    dispatch: SimpleNamespace, intent: Any, name: str
) -> None:
    dispatch.recognize.return_value = intent
    dispatch.catalogue.return_value = [native_commands.Binding("B1", name, "Flight")]
    assert (
        nc.reply(dispatch.settings, "please move the control", dispatch.stop)
        == "native sent/unverified"
    )
    dispatch.native.assert_called_once_with(
        dispatch.profile, "F-15C", "B1", True, dispatch.stop, expected_session="one"
    )


@pytest.mark.parametrize(
    "bindings",
    [
        [],
        [
            native_commands.Binding("B1", "Navigation lights", "System"),
            native_commands.Binding("B2", "Navigation lights", "System"),
        ],
        [native_commands.Binding("B1", "Navigation lights", "System", "device required")],
    ],
)
def test_missing_ambiguous_unavailable_binding_is_not_executed(
    dispatch: SimpleNamespace, bindings: list[native_commands.Binding]
) -> None:
    dispatch.catalogue.return_value = bindings
    assert "No command sent" in mc._native(
        dispatch.profile, "F-15C", "Navigation lights", dispatch.settings, dispatch.stop, "one"
    )
    dispatch.native.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "state"),
    [
        ("unspecified", "on"),
        ("navigation", "on"),
        ("navigation", "off"),
        ("landing", "on"),
        ("cockpit", "on"),
    ],
)
def test_fc3_lights_never_turn_state_request_into_toggle(
    dispatch: SimpleNamespace, kind: str, state: str
) -> None:
    dispatch.recognize.return_value = Lights.model_validate({"kind": kind, "state": state})
    assert nc.reply(dispatch.settings, "lights on", dispatch.stop)
    dispatch.native.assert_not_called()
    dispatch.bios.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("navigation", "Navigation lights"),
        ("anti_collision", "Anti-collision lights"),
        ("landing", "Gear Light Near/Far/Off"),
    ],
)
def test_fc3_explicit_toggle_resolves_reviewed_kind(
    dispatch: SimpleNamespace, kind: str, name: str
) -> None:
    dispatch.recognize.return_value = Lights.model_validate({"kind": kind, "state": "toggle"})
    dispatch.catalogue.return_value = [native_commands.Binding("B1", name, "System")]
    assert nc.reply(dispatch.settings, "toggle lights", dispatch.stop) == "native sent/unverified"


@pytest.mark.parametrize(
    ("aircraft", "kind", "state", "identifier", "value"),
    [
        ("P-51D", "landing", "on", "LANDING_LIGHT", 1),
        ("P-51D", "landing", "off", "LANDING_LIGHT", 0),
        ("P-51D", "cockpit", "bright", "COCKPIT_LIGHTS", 65535),
        ("P-51D", "cockpit", "off", "COCKPIT_LIGHTS", 0),
        ("P-51D", "wing", "dim", "WING_LTS", 0),
        ("P-51D", "wing", "off", "WING_LTS", 1),
        ("P-51D", "tail", "on", "TAIL_LTS", 2),
        ("F-14B", "taxi", "on", "PLT_TAXI_LIGHT", 1),
        ("F-14B", "anti_collision", "off", "PLT_ANTICOL_LIGHT", 0),
        ("F-14B", "wing", "dim", "PLT_POS_LIGHT_WING", 0),
        ("F-14B", "tail", "off", "PLT_POS_LIGHT_TAIL", 1),
        ("F-14B", "tail", "bright", "PLT_POS_LIGHT_TAIL", 2),
    ],
)
def test_audited_bios_light_states_preserve_aircraft_specific_off_position(
    dispatch: SimpleNamespace, *, aircraft: str, kind: str, state: str, identifier: str, value: int
) -> None:
    dispatch.status.return_value = {"aircraft": aircraft, "session": "one"}
    dispatch.recognize.return_value = Lights.model_validate({"kind": kind, "state": state})
    assert "control position unconfirmed" in str(
        nc.reply(dispatch.settings, "set the lights", dispatch.stop)
    )
    dispatch.bios.assert_called_once_with(
        dispatch.profile,
        aircraft,
        identifier,
        "set_state",
        value,
        True,
        dispatch.stop,
        expected_session="one",
    )


@pytest.mark.parametrize(
    ("aircraft", "kind", "state"),
    [
        ("F-14B", "cockpit", "on"),
        ("P-51D", "navigation", "on"),
        ("P-51D", "landing", "toggle"),
        ("F-14B", "taxi", "dim"),
    ],
)
def test_unaudited_bios_light_meaning_requires_clarification(
    dispatch: SimpleNamespace, aircraft: str, kind: str, state: str
) -> None:
    dispatch.status.return_value = {"aircraft": aircraft, "session": "one"}
    dispatch.recognize.return_value = Lights.model_validate({"kind": kind, "state": state})
    assert "No command sent" in str(nc.reply(dispatch.settings, "lights", dispatch.stop))
    dispatch.bios.assert_not_called()


@pytest.mark.parametrize(("setting", "value"), [("maximum", -1.0), ("idle", 1.0)])
def test_fc3_throttle_endpoints_use_audited_inverted_axis(
    dispatch: SimpleNamespace, setting: str, value: float
) -> None:
    dispatch.recognize.return_value = Throttle.model_validate({"setting": setting})
    dispatch.catalogue.return_value = [
        native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis")
    ]
    assert nc.reply(dispatch.settings, "change throttle", dispatch.stop) == "axis sent/unverified"
    dispatch.axis.assert_called_once_with(
        dispatch.profile,
        "F-15C",
        "axis_a2004cdnil",
        value,
        True,
        dispatch.stop,
        expected_session="one",
    )


@pytest.mark.parametrize(
    ("setting", "name"), [("increase", "Throttle Step Up"), ("decrease", "Throttle Step Down")]
)
def test_relative_throttle_uses_single_step(
    dispatch: SimpleNamespace, setting: str, name: str
) -> None:
    dispatch.recognize.return_value = Throttle.model_validate({"setting": setting})
    dispatch.catalogue.return_value = [native_commands.Binding("B1", name, "Flight")]
    assert nc.reply(dispatch.settings, "throttle", dispatch.stop) == "native sent/unverified"
    dispatch.axis.assert_not_called()


@pytest.mark.parametrize(
    "bindings",
    [
        [],
        [native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis", "unavailable")],
        [native_commands.Binding("axis_a2005cdnil", "Throttle Both", "Axis")],
        [native_commands.Binding("axis_a2004cdnil", "Different", "Axis")],
    ],
)
def test_throttle_requires_exact_available_both_engine_axis(
    dispatch: SimpleNamespace, bindings: list[native_commands.Binding]
) -> None:
    dispatch.recognize.return_value = Throttle(setting="maximum")
    dispatch.catalogue.return_value = bindings
    assert "No command sent" in str(nc.reply(dispatch.settings, "full throttle", dispatch.stop))
    dispatch.axis.assert_not_called()


@pytest.mark.parametrize(
    ("aircraft", "setting"),
    [("F-15C", "afterburner"), ("F-15C", "afterburner_off"), ("P-51D", "maximum")],
)
def test_unsupported_throttle_or_unverified_detent_never_guessed(
    dispatch: SimpleNamespace, aircraft: str, setting: str
) -> None:
    dispatch.status.return_value = {"aircraft": aircraft, "session": "one"}
    dispatch.recognize.return_value = Throttle.model_validate({"setting": setting})
    assert "No command sent" in str(nc.reply(dispatch.settings, "afterburner", dispatch.stop))
    dispatch.axis.assert_not_called()


@pytest.mark.parametrize("aircraft", ["P-51D", "A-10A", "Su-25", "Su-25T"])
@pytest.mark.parametrize("setting", ["afterburner", "full_afterburner", "afterburner_off"])
def test_afterburner_intent_never_becomes_maximum_on_nonafterburning_aircraft(
    dispatch: SimpleNamespace,
    aircraft: str,
    setting: str,
) -> None:
    dispatch.status.return_value = {"aircraft": aircraft, "session": "one"}
    dispatch.recognize.return_value = Throttle.model_validate({"setting": setting})
    assert "has no afterburner" in str(nc.reply(dispatch.settings, "afterburner", dispatch.stop))
    dispatch.axis.assert_not_called()
    dispatch.native.assert_not_called()
    dispatch.bios.assert_not_called()


def test_explicit_full_afterburner_uses_both_engine_maximum_only_on_audited_jet(
    dispatch: SimpleNamespace,
) -> None:
    dispatch.recognize.return_value = Throttle(setting="full_afterburner")
    dispatch.catalogue.return_value = [
        native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis")
    ]
    nc.reply(dispatch.settings, "full afterburner", dispatch.stop)
    assert dispatch.axis.call_args.args[3] == -1.0


@pytest.mark.parametrize("confidence", [0.1, 0.35, 0.749])
def test_low_confidence_typed_intent_is_only_available_for_clarification(
    monkeypatch: pytest.MonkeyPatch,
    confidence: float,
) -> None:
    client = SimpleNamespace(complete=lambda _text: model_reply(confidence=confidence))
    monkeypatch.setattr(needle_commands, "_client", lambda _aircraft: client)
    with pytest.raises(UncertainIntentError) as error:
        needle_commands.recognize("F-15C", "lights on")
    assert error.value.intent == Lights(kind="navigation", state="on")


@pytest.mark.parametrize(
    ("intent", "aircraft", "guidance"),
    [
        (Lights(kind="unspecified", state="on"), "F-15C", "Which lights"),
        (Throttle(setting="afterburner"), "F-15C", "Do you mean"),
        (Throttle(setting="afterburner"), "P-51D", "has no afterburner"),
        (Gear(state="up"), "F-15C", "not sure"),
    ],
)
def test_uncertain_local_proposals_clarify_without_execution(
    dispatch: SimpleNamespace,
    intent: Any,
    aircraft: str,
    guidance: str,
) -> None:
    dispatch.recognize.side_effect = UncertainIntentError(intent)
    dispatch.status.return_value = {"aircraft": aircraft, "session": "one"}
    assert guidance in str(nc.reply(dispatch.settings, "control please", dispatch.stop))
    dispatch.gear.assert_not_called()
    dispatch.axis.assert_not_called()
    dispatch.bios.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [None, ValueError("uncertain"), UncertainIntentError(Gear(state="up"))],
)
def test_cloud_typed_fallback_preserves_phrase_and_original_session(
    dispatch: SimpleNamespace,
    failure: Exception | None,
) -> None:
    dispatch.recognize.return_value = None
    dispatch.recognize.side_effect = failure
    dispatch.catalogue.return_value = [native_commands.Binding("B1", "Airbrake On", "Flight")]
    fallback = MagicMock(return_value=Airbrake(state="extend"))
    assert (
        nc.reply(dispatch.settings, "please open the speed brake", dispatch.stop, fallback=fallback)
        == "native sent/unverified"
    )
    fallback.assert_called_once_with("F-15C", "please open the speed brake")
    dispatch.status.assert_called_once_with(dispatch.profile)
    assert dispatch.native.call_args.kwargs["expected_session"] == "one"


@pytest.mark.parametrize("answer", [None, "Which lights do you mean?"])
def test_cloud_no_action_or_clarification_never_executes(
    dispatch: SimpleNamespace, answer: str | None
) -> None:
    dispatch.recognize.return_value = None
    result = nc.reply(dispatch.settings, "lights on", dispatch.stop, fallback=lambda *_args: answer)
    assert result == answer if answer else "No command sent" in str(result)
    dispatch.native.assert_not_called()
    dispatch.axis.assert_not_called()
    dispatch.bios.assert_not_called()


def test_cloud_failure_propagates_without_aircraft_action(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.return_value = None
    with pytest.raises(OSError, match="cloud offline"):
        nc.reply(
            dispatch.settings,
            "gear down",
            dispatch.stop,
            fallback=MagicMock(side_effect=OSError("cloud offline")),
        )
    dispatch.gear.assert_not_called()


def test_cloud_inference_cancellation_prevents_dispatch(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.return_value = None

    def fallback(_aircraft: str, _text: str) -> Gear:
        dispatch.stop.set()
        return Gear(state="down")

    with pytest.raises(InterruptedError):
        nc.reply(dispatch.settings, "gear down", dispatch.stop, fallback=fallback)
    dispatch.gear.assert_not_called()


def test_already_cancelled_request_does_not_call_cloud(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.return_value = None
    dispatch.stop.set()
    fallback = MagicMock()
    with pytest.raises(InterruptedError):
        nc.reply(dispatch.settings, "gear down", dispatch.stop, fallback=fallback)
    fallback.assert_not_called()


def test_good_local_intent_does_not_call_cloud(dispatch: SimpleNamespace) -> None:
    fallback = MagicMock()
    nc.reply(dispatch.settings, "lights on", dispatch.stop, fallback=fallback)
    fallback.assert_not_called()


def test_explanation_with_polite_prefix_is_not_an_action(dispatch: SimpleNamespace) -> None:
    fallback = MagicMock()
    assert (
        nc.reply(
            dispatch.settings, "Briefly explain afterburners", dispatch.stop, fallback=fallback
        )
        is None
    )
    dispatch.recognize.assert_not_called()
    fallback.assert_not_called()


def test_cloud_proposal_cannot_bypass_execution_opt_in(dispatch: SimpleNamespace) -> None:
    dispatch.recognize.return_value = None
    settings = dispatch.settings.model_copy(update={"allow_commands": False})
    result = nc.reply(
        settings, "full throttle", dispatch.stop, fallback=lambda *_: Throttle(setting="maximum")
    )
    assert "Enable cockpit commands" in str(result)
    dispatch.axis.assert_not_called()


def test_cloud_function_payload_requires_function_call_type() -> None:
    """An otherwise valid proposal must not mask a malformed tool-call discriminator."""
    payload = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "type": "unknown",
                            "function": {
                                "name": "set_throttle",
                                "arguments": '{"setting":"maximum"}',
                            },
                        }
                    ]
                }
            }
        ]
    }
    assert "No command sent" in str(cloud_commands.parse(json.dumps(payload).encode()))
