# SPDX-License-Identifier: GPL-3.0-or-later
"""Published JSON schemas and strict companion boundary contracts."""

import importlib
import json
import pkgutil
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from dcsctl import core
from dcsctl.core.chat import ChatSettings, ChatText, Proposal, deterministic_proposal

jsonschema = importlib.import_module("jsonschema")


def model_types() -> list[type[BaseModel]]:
    result = set()
    for info in pkgutil.iter_modules(core.__path__):
        module = importlib.import_module(f"dcsctl.core.{info.name}")
        for value in vars(module).values():
            if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel:
                result.add(value)
    return sorted(result, key=lambda model: (model.__module__, model.__name__))


@pytest.mark.parametrize("model", model_types(), ids=lambda model: model.__name__)
def test_all_boundary_models_publish_valid_json_schemas(model: type[BaseModel]) -> None:
    for mode in ("validation", "serialization"):
        schema = model.model_json_schema(mode=mode)
        jsonschema.Draft202012Validator.check_schema(schema)
        assert json.loads(json.dumps(schema)) == schema
        assert schema.get("additionalProperties") is False


@pytest.mark.parametrize(
    "value",
    [
        ChatSettings(),
        ChatSettings(cockpit_commands=True, debug_execution=True, local_interpreter="lfm"),
        ChatSettings(backend="openrouter", router="needle", allow_commands=True),
        Proposal(action="landing_gear", state="up"),
        Proposal(action="landing_gear", state="down"),
    ],
)
def test_companion_model_json_roundtrip_and_schema_agree(value: BaseModel) -> None:
    document = json.loads(value.model_dump_json())
    jsonschema.validate(document, type(value).model_json_schema())
    assert type(value).model_validate_json(json.dumps(document)) == value


@pytest.mark.parametrize(
    "changes",
    [
        {"backend": "unknown"},
        {"router": "cloud"},
        {"allow_commands": "true"},
        {"cockpit_commands": "true"},
        {"debug_execution": 1},
        {"allow_gear": 1},
        {"cloud_model": "x" * 201},
        {"dcs_dir": "x" * 1001},
        {"api_key": "must-not-be-persisted"},
        {"allow_commands": None},
    ],
)
def test_settings_reject_unknown_coerced_and_unbounded_values(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(changes)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(changes, ChatSettings.model_json_schema())


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "fire", "state": "up"},
        {"action": "landing_gear", "state": 1},
        {"action": "landing_gear", "state": "down", "execute": True},
    ],
)
def test_proposal_cannot_gain_new_actions_or_authority(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Proposal.model_validate(payload)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, Proposal.model_json_schema())


def test_chat_text_bounds_and_frozen_settings() -> None:
    text = TypeAdapter(ChatText)
    assert text.validate_python("  hello  ") == "hello"
    assert len(text.validate_python("x" * 8000)) == 8000
    for invalid in ("", "   ", "x" * 8001, None, 123):
        with pytest.raises(ValidationError):
            text.validate_python(invalid)
    settings = ChatSettings()
    with pytest.raises(ValidationError, match="frozen"):
        setattr(settings, "allow_commands", True)  # noqa: B010 - exercise runtime frozen validation


@pytest.mark.parametrize(
    ("phrase", "state"),
    [
        ("gear up", "up"),
        ("landing gear up", "up"),
        ("raise landing gear", "up"),
        ("gear down", "down"),
        ("landing gear down", "down"),
        ("lower landing gear", "down"),
    ],
)
def test_every_local_gear_alias_has_exact_semantics(phrase: str, state: str) -> None:
    proposal = deterministic_proposal(phrase)
    assert proposal is not None
    assert proposal.action == "landing_gear"
    assert proposal.state == state
