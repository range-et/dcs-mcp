# SPDX-License-Identifier: GPL-3.0-or-later
"""Completions reflect the installed catalogue and never execute commands."""

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import command_completion as completion
from dcsctl.adapters import dcs_tools, slash_commands
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings


def test_catalogue_completion_cache_and_prompt_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    assert completion.suggest(store, "a", "/fl") == ()
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path)))
    state = {"aircraft": "F-15C", "session": "one"}
    monkeypatch.setattr(dcs_tools, "identity", lambda *_a: dict(state))
    tools = (
        Tool("native", "a", "bind", "Flaps Up", "Flight"),
        Tool("native", "b", "bind", "Flaps Landing Position", "Flight"),
    )
    inventory = MagicMock(return_value=tools)
    monkeypatch.setattr(dcs_tools, "commands", inventory)
    completion._cache.clear()
    assert completion.suggest(store, "a", "/fl")[0] == "/flaps"
    assert completion.suggest(store, "a", "/fl")[0] == "/flaps"
    assert inventory.call_count == 1
    assert completion.native(store, "a", "123-1\n/fl").startswith("123-1\n/flaps")
    with pytest.raises(ValueError, match="completion"):
        completion.native(store, "a", "invalid")
    assert completion.suggest(store, "a", "") == ()
    assert completion.suggest(store, "a", "x" * 4001) == ()
    assert completion.suggest(store, "a", "ordinary sentence") == ()
    slash_commands.reply(store, "a", "/flaps", threading.Event())
    assert "up" in completion.suggest(store, "a", "u")
    state["session"] = "two"
    assert completion.suggest(store, "a", "u") == ()
    assert completion.suggest(store, "a", "/fl")[0] == "/flaps"
    monkeypatch.setattr(time, "monotonic", lambda: 999999999999.0)
    assert completion.suggest(store, "a", "/fl")[0] == "/flaps"
