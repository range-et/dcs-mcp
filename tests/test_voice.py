# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for offline voice core helpers, STT/PTT adapters, and ChatWindow voice UX."""

from __future__ import annotations

import builtins
import ctypes
import importlib
import importlib.util
import io
import struct
import sys
import tkinter as tk
import types
import wave
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import chat_ui
from dcsctl.adapters import voice as voice_adapter
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.voice import (
    MAX_RECORD_BYTES,
    MIN_RECORD_BYTES,
    SAMPLE_RATE_HZ,
    VoiceModel,
    clean_transcript,
    compute_rms_pcm16,
    normalize_ptt_key,
    ptt_vk_code,
)


def _tone_pcm16(num_samples: int = 8000, amplitude: int = 2000) -> bytes:
    return struct.pack(f"<{num_samples}h", *([amplitude, -amplitude] * (num_samples // 2)))


class _FakeCapture:
    def __init__(self, payload: bytes = b"") -> None:
        self.payload = payload
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def stop(self) -> bytes:
        self.stopped += 1
        return self.payload


class _FakeTranscriber:
    def __init__(self, text: str = "gear down") -> None:
        self.text = text
        self.calls: list[tuple[bytes, VoiceModel]] = []

    def transcribe(self, pcm16: bytes, model: VoiceModel) -> str:
        self.calls.append((pcm16, model))
        return self.text


class _FakePoller:
    def __init__(self) -> None:
        self.pressed = False

    def is_pressed(self, _vk_code: int) -> bool:
        return self.pressed


def test_core_voice_helpers_and_settings() -> None:
    assert ptt_vk_code("F8") == 0x77
    assert ptt_vk_code("None") is None
    assert ptt_vk_code("UnknownKey") is None
    assert normalize_ptt_key("F9") == "F9"
    assert normalize_ptt_key("invalid") == "F8"
    assert normalize_ptt_key(123) == "F8"

    assert compute_rms_pcm16(b"") == 0.0
    assert compute_rms_pcm16(b"\x01") == 0.0
    assert compute_rms_pcm16(_tone_pcm16(100, 1000)) == pytest.approx(1000.0)

    assert clean_transcript("  gear\n  down  ") == "gear down"
    assert clean_transcript("   ") == ""
    assert clean_transcript("[BLANK_AUDIO]") == ""
    assert len(clean_transcript("a" * 9000)) == 8000

    settings = ChatSettings.model_validate({"voice_ptt_key": "bogus"})
    assert settings.voice_ptt_key == "F8"
    assert settings.voice_auto_send is True
    assert settings.voice_model == "base.en"


def test_pcm16_to_wav_bytes_and_dependency_check(monkeypatch: pytest.MonkeyPatch) -> None:
    pcm = _tone_pcm16(400, 500)
    wav_bytes = voice_adapter.pcm16_to_wav_bytes(pcm)
    with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == SAMPLE_RATE_HZ
        assert reader.readframes(400) == pcm

    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: object())
    assert voice_adapter.voice_dependency_error() is None
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    err = voice_adapter.voice_dependency_error()
    assert err is not None
    assert "sounddevice" in err
    assert "faster_whisper" in err


def test_sounddevice_capture_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    capture = voice_adapter.SoundDeviceCapture()
    assert capture.stop() == b""

    def fail_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", fail_import)
    with pytest.raises(DcsctlError, match="uv sync --extra voice"):
        capture.start()

    created: dict[str, Any] = {}

    class FakeStream:
        def __init__(self, **kwargs: Any) -> None:
            created["kwargs"] = kwargs
            self.started = False
            self.stopped = False
            self.closed = False

        def start(self) -> None:
            self.started = True

        def stop(self) -> None:
            self.stopped = True

        def close(self) -> None:
            self.closed = True

    fake_sd = types.SimpleNamespace(RawInputStream=FakeStream)
    monkeypatch.setattr(importlib, "import_module", lambda _name: fake_sd)
    capture.start()
    callback = created["kwargs"]["callback"]
    callback(b"\x01\x02" * 10, 10, None, None)
    callback(b"\x03" * (MAX_RECORD_BYTES + 100), 0, None, None)
    callback(b"\x04\x05", 1, None, None)
    data = capture.stop()
    assert len(data) == MAX_RECORD_BYTES


def test_faster_whisper_transcriber_and_caching(monkeypatch: pytest.MonkeyPatch) -> None:
    transcriber = voice_adapter.FasterWhisperTranscriber()

    def fail_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", fail_import)
    with pytest.raises(DcsctlError, match="uv sync --extra voice"):
        transcriber.transcribe(_tone_pcm16(), "base.en")

    loads: list[tuple[str, str, str]] = []

    class FakeModel:
        def __init__(self, name: str, *, device: str, compute_type: str) -> None:
            loads.append((name, device, compute_type))

        def transcribe(self, _stream: Any, **_kwargs: Any) -> tuple[list[Any], None]:
            segs = [
                types.SimpleNamespace(text="  gear "),
                types.SimpleNamespace(text="   "),
                types.SimpleNamespace(text="down  "),
            ]
            return segs, None

    class FakeArray:
        def astype(self, _dtype: object) -> FakeArray:
            return self

        def __truediv__(self, _other: float) -> FakeArray:
            return self

    fake_np = types.SimpleNamespace(
        int16="int16",
        float32="float32",
        frombuffer=lambda _buf, dtype=None: FakeArray(),
    )
    fake_fw = types.SimpleNamespace(WhisperModel=FakeModel)

    def fake_import(name: str) -> Any:
        if name == "faster_whisper":
            return fake_fw
        return fake_np

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert transcriber.transcribe(_tone_pcm16(), "base.en") == "gear down"
    assert transcriber.transcribe(_tone_pcm16(), "base.en") == "gear down"
    assert transcriber.transcribe(_tone_pcm16(), "tiny.en") == "gear down"
    assert loads == [("base.en", "cpu", "int8"), ("tiny.en", "cpu", "int8")]


def test_windows_key_poller(monkeypatch: pytest.MonkeyPatch) -> None:
    poller = voice_adapter.WindowsKeyPoller()
    monkeypatch.setattr(sys, "platform", "linux")
    assert poller.is_pressed(0x77) is False

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", None, raising=False)
    assert poller.is_pressed(0x77) is False

    fake_user32 = types.SimpleNamespace(GetAsyncKeyState=lambda vk: 0x8000 if vk == 0x77 else 0)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=fake_user32), raising=False)
    assert poller.is_pressed(0x77) is True
    assert poller.is_pressed(0x78) is False


def test_voice_controller_lifecycle_and_ptt() -> None:
    tone = _tone_pcm16(MIN_RECORD_BYTES // 2, 2000)
    cap = _FakeCapture(tone)
    stt = _FakeTranscriber("  flaps down ")
    poller = _FakePoller()
    ctrl = voice_adapter.VoiceController(capture=cap, transcriber=stt, poller=poller)

    assert ctrl.stop_listening() == b""
    assert ctrl.start_listening() is True
    assert ctrl.start_listening() is False
    assert ctrl.state == "listening"
    assert ctrl.stop_listening() == tone
    assert getattr(ctrl, "state") == "transcribing"  # noqa: B009
    assert ctrl.transcribe(tone, "base.en") == "flaps down"
    assert getattr(ctrl, "state") == "idle"  # noqa: B009

    # Too short or silent returns empty and resets to idle.
    cap.payload = b"\x00" * 100
    assert ctrl.start_listening() is True
    assert ctrl.stop_listening() == b""
    assert getattr(ctrl, "state") == "idle"  # noqa: B009

    cap.payload = b"\x00" * MIN_RECORD_BYTES
    assert ctrl.start_listening() is True
    assert ctrl.stop_listening() == b""
    assert getattr(ctrl, "state") == "idle"  # noqa: B009

    # Global PTT edge transitions and disabling mid-hold.
    assert ctrl.poll_ptt("None") == "none"
    assert ctrl.poll_ptt("F8") == "none"
    poller.pressed = True
    assert ctrl.poll_ptt("F8") == "start"
    assert ctrl.poll_ptt("F8") == "none"
    assert ctrl.poll_ptt("None") == "stop"
    assert ctrl.poll_ptt("None") == "none"

    poller.pressed = True
    assert ctrl.poll_ptt("F8") == "start"
    poller.pressed = False
    assert ctrl.poll_ptt("F8") == "stop"

    # Close stops active capture and is safe when idle.
    ctrl.close()
    assert ctrl.start_listening() is True
    ctrl.close()
    assert getattr(ctrl, "state") == "idle"  # noqa: B009
    assert cap.stopped >= 4
    assert isinstance(builtins.str, type)


@pytest.fixture
def voice_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> chat_ui.ChatWindow:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(chat_ui, "prepare_taskbar", MagicMock())
    monkeypatch.setattr(chat_ui, "set_window_icon", MagicMock())
    for name in ("Tk", "Toplevel", "Listbox"):
        monkeypatch.setattr(tk, name, MagicMock())
    monkeypatch.setattr(tk, "StringVar", lambda **_kwargs: MagicMock())
    monkeypatch.setattr(tk, "BooleanVar", lambda **_kwargs: MagicMock(get=lambda: False))
    for name in (
        "Frame",
        "LabelFrame",
        "Button",
        "Label",
        "Entry",
        "Combobox",
        "Checkbutton",
        "Style",
    ):
        monkeypatch.setattr(ttk, name, MagicMock())
    monkeypatch.setattr(scrolledtext, "ScrolledText", MagicMock())
    monkeypatch.setattr(messagebox, "askyesno", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(messagebox, "showerror", MagicMock())
    monkeypatch.setattr(messagebox, "showinfo", MagicMock())
    monkeypatch.setattr(chat_ui, "ThreadPoolExecutor", MagicMock())
    tone = _tone_pcm16(MIN_RECORD_BYTES // 2, 2000)
    ctrl = voice_adapter.VoiceController(
        capture=_FakeCapture(tone),
        transcriber=_FakeTranscriber("gear down"),
        poller=_FakePoller(),
    )
    return chat_ui.ChatWindow(ChatStore(tmp_path), None, voice=ctrl)


def test_chat_window_voice_auto_send_and_dictate(voice_window: chat_ui.ChatWindow) -> None:
    poller = voice_window.voice.poller
    assert isinstance(poller, _FakePoller)
    entry = MagicMock()
    entry.get.return_value = ""
    voice_window.entry = entry
    pool = MagicMock()
    voice_task: Future[str] = Future()
    chat_task: Future[str] = Future()
    pool.submit.side_effect = [voice_task, chat_task]
    voice_window.pool = pool

    # Hold global PTT -> starts listening; release -> submits transcription.
    poller.pressed = True
    voice_window._poll_voice()
    assert voice_window.voice.state == "listening"
    voice_window._voice_start()  # Ignored while already listening.

    poller.pressed = False
    voice_window._poll_voice()
    assert voice_window.voice_job is voice_task
    voice_window._poll_voice()  # Still running.

    # Complete transcription -> auto-sends into active chat transcript.
    voice_task.set_result("gear down")
    voice_window._poll_voice()
    assert getattr(voice_window, "voice_job") is None  # noqa: B009
    assert voice_window.store.messages(voice_window.active) == [
        {"role": "user", "text": "gear down"}
    ]

    # Busy chat falls back to putting transcript in input box so nothing is lost.
    voice_window._deliver_transcript("flaps half")
    entry.insert.assert_called_with(0, "flaps half")

    # Dictate-only mode appends to existing draft in entry box.
    voice_window.jobs.clear()
    voice_window.store.save_settings(ChatSettings(voice_auto_send=False))
    entry.get.return_value = "existing"
    voice_window._deliver_transcript("command")
    entry.insert.assert_called_with(0, "existing command")

    # Empty transcript notifies status without modifying chat.
    voice_window._deliver_transcript("")
    voice_window.status.set.assert_called_with("No speech detected.")  # type: ignore[attr-defined]


def test_chat_window_voice_error_paths_and_close(
    voice_window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    voice_window._voice_stop()  # No-op when idle.

    # Start failure surfaces error cleanly.
    monkeypatch.setattr(
        voice_window.voice, "start_listening", MagicMock(side_effect=DcsctlError("no mic"))
    )
    voice_window._voice_start()
    voice_window.status.set.assert_called_with("no mic")  # type: ignore[attr-defined]

    # Stop failure surfaces error cleanly.
    voice_window.voice.state = "listening"
    monkeypatch.setattr(
        voice_window.voice, "stop_listening", MagicMock(side_effect=OSError("device lost"))
    )
    voice_window._voice_stop()
    voice_window.status.set.assert_called_with("device lost")  # type: ignore[attr-defined]

    # Silence on stop resets cleanly.
    voice_window.voice.state = "listening"
    monkeypatch.setattr(voice_window.voice, "stop_listening", MagicMock(return_value=b""))
    voice_window._voice_stop()
    voice_window.status.set.assert_called_with("No speech detected.")  # type: ignore[attr-defined]

    # Transcription worker exception displays cleanly.
    bad_job: Future[str] = Future()
    bad_job.set_exception(RuntimeError("model load failed"))
    voice_window.voice_job = bad_job
    voice_window._poll_voice()
    voice_window.status.set.assert_called_with("Voice unavailable: model load failed")  # type: ignore[attr-defined]

    # Submit failure in auto-send mode displays cleanly.
    monkeypatch.setattr(voice_window, "_submit", MagicMock(side_effect=OSError("db locked")))
    voice_window._deliver_transcript("gear up")
    voice_window.status.set.assert_called_with("db locked")  # type: ignore[attr-defined]

    # Close sets stop event and does not reschedule _poll_voice.
    voice_window._close()
    voice_window._poll_voice()
    assert voice_window.stop.is_set()
