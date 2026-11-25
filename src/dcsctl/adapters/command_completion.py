# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only completion suggestions derived from installed control labels."""

import re
import threading
import time
from pathlib import Path

from dcsctl.adapters import dcs_tools, slash_commands
from dcsctl.adapters.chat_store import ChatStore

_cache: dict[tuple[str, str, str], tuple[float, tuple[str, ...]]] = {}
_lock = threading.Lock()


def names(labels: list[str]) -> tuple[str, ...]:
    result = set()
    for label in labels:
        words = re.findall(r"[a-z0-9]+", label.lower())
        for start in range(len(words)):
            for end in range(start + 1, len(words) + 1):
                result.add(" ".join(words[start:end]))
    return tuple(sorted(result, key=lambda value: (len(value.split()), len(value), value)))


def suggest(store: ChatStore, chat: str, text: str) -> tuple[str, ...]:
    if not text or len(text) > 4000 or not store.settings().dcs_dir:
        return ()
    profile = Path(store.settings().dcs_dir)
    state = dcs_tools.identity(profile)
    key = (str(profile.resolve()), state["aircraft"], state["session"])
    prefix = text.lower()
    if prefix.startswith("/"):
        with _lock:
            cached = _cache.get(key)
        if cached is None or cached[0] < time.monotonic():
            tools = dcs_tools.commands(profile, state["aircraft"])
            choices = tuple("/" + name for name in names([tool.label for tool in tools]))
            choices += ("/commands", "/telemetry", "/read", "/status", "/cancel")
            with _lock:
                _cache.clear()
                _cache[key] = (time.monotonic() + 30, choices)
        else:
            choices = cached[1]
    else:
        with slash_commands._lock:
            prompt = slash_commands._pending.get((str(store.path.resolve()), chat))
        if (
            prompt is None
            or prompt.value
            or prompt.expires < time.monotonic()
            or (prompt.aircraft, prompt.session) != (state["aircraft"], state["session"])
        ):
            return ()
        choices = names([tool.label for tool in prompt.tools])
    return tuple(choice for choice in choices if choice.startswith(prefix) and choice != prefix)[:5]


def native(store: ChatStore, chat: str, request: str) -> str:
    ident, separator, prefix = request.partition("\n")
    if not separator or not re.fullmatch(r"[0-9-]{1,64}", ident):
        raise ValueError("Invalid completion request.")
    return ident + "\n" + "\n".join(suggest(store, chat, prefix))
