# SPDX-License-Identifier: GPL-3.0-or-later
"""Cloud request privacy and response/error boundaries with fake HTTP transport."""

import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from dcsctl.adapters.chat_backend import NoRedirect, cloud_reply
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings


def test_cloud_text_only_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.save_settings(ChatSettings(backend="openrouter"))
    store.append(chat, "user", "Explain the landing checklist")
    captured: list[urllib.request.Request] = []

    def open_request(request: urllib.request.Request, *, timeout: int) -> io.BytesIO:
        captured.append(request)
        assert timeout == 45
        return io.BytesIO(b'{"choices":[{"message":{"content":"Checklist reply"}}]}')

    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *_args: SimpleNamespace(open=open_request)
    )
    assert cloud_reply(store, chat, "test-secret") == "Checklist reply"
    request = captured[0]
    assert request.full_url == "https://openrouter.ai/api/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer test-secret"
    assert isinstance(request.data, bytes)
    payload = json.loads(request.data)
    assert "tools" not in payload
    assert payload["messages"][-1]["content"] == "Explain the landing checklist"
    assert payload["model"] == "openrouter/free"
    assert b"test-secret" not in store.path.read_bytes()
    assert NoRedirect().redirect_request(None, None, 302, "", None, "https://other.test") is None


@pytest.mark.parametrize(
    "response",
    [b"x", b"{}", b'{"choices":[]}', b'{"choices":[{"message":{"content":null}}]}', b"x" * 65537],
)
def test_cloud_rejects_invalid_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response: bytes
) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_args: SimpleNamespace(open=lambda *_a, **_k: io.BytesIO(response)),
    )
    with pytest.raises(ValueError, match="OpenRouter"):
        cloud_reply(store, chat, "test-key")


def test_cloud_errors_do_not_expose_provider_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise urllib.error.HTTPError("https://openrouter.ai", 401, "secret", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: SimpleNamespace(open=fail))
    with pytest.raises(RuntimeError, match="HTTP 401") as error:
        cloud_reply(store, chat, "secret")
    assert "secret" not in str(error.value)
    with pytest.raises(ValueError, match="API key"):
        cloud_reply(store, chat, "")
