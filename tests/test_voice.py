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
import time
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
    CAPTURE_QUEUE_FRAMES,
    GATE_HANG_FRAMES,
    GATE_MAX_FRAMES,
    GATE_MIN_SPEECH_FRAMES,
    MAX_RECORD_BYTES,
    MIN_RECORD_BYTES,
    PREROLL_FRAMES,
    SAMPLE_RATE_HZ,
    GateState,
    UtteranceSegmenter,
    VoiceModel,
    clean_transcript,
    compute_rms_pcm16,
    gate_step,
    match_wake_word,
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
    assert clean_transcript("Hey Joker, brake lock.") == "Hey Joker, brake lock."
    assert clean_transcript("ILLS button") == "ILLS button"
    assert clean_transcript("pop the speed break") == "pop the speed break"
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

    loads: list[tuple[str, str, str, int]] = []

    class FakeModel:
        def __init__(
            self, name: str, *, device: str, compute_type: str, cpu_threads: int = 0
        ) -> None:
            loads.append((name, device, compute_type, cpu_threads))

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
    transcriber.set_hotwords(["Joker", "Stennis"])
    transcriber.warm("base.en")
    assert transcriber.transcribe(_tone_pcm16(), "base.en") == "gear down"
    assert transcriber.transcribe(_tone_pcm16(), "base.en") == "gear down"
    assert transcriber.transcribe(_tone_pcm16(), "tiny.en") == "gear down"
    expected_threads = transcriber._cpu_threads
    assert loads == [
        ("base.en", "cpu", "int8", expected_threads),
        ("tiny.en", "cpu", "int8", expected_threads),
    ]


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
    for name in ("Tk", "Toplevel", "Listbox", "Canvas"):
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
        "Scrollbar",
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
    preempt_task: Future[str] = Future()
    pool.submit.side_effect = [voice_task, chat_task, preempt_task]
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

    # Default busy auto-send preempts/cancels the in-flight command (NO silent queueing!).
    voice_window._deliver_transcript("flaps half")
    assert not voice_window._queued_voice
    assert voice_window.store.messages(voice_window.active)[-1] == {
        "role": "user",
        "text": "flaps half",
    }

    # Explicit 'queue ...' prefix queues the command instead of preempting.
    voice_window._deliver_transcript("queue check fuel")
    assert list(voice_window._queued_voice) == [(voice_window.active, "check fuel")]
    voice_window._queued_voice.clear()

    # Dictate-only mode inserts into empty entry box and appends to existing draft.
    voice_window.jobs.clear()
    voice_window.store.save_settings(ChatSettings(voice_auto_send=False))
    entry.get.return_value = ""
    voice_window._deliver_transcript("flaps half")
    entry.insert.assert_called_with(0, "flaps half")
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


_QUIET = b"\x00\x00" * 480
_LOUD = struct.pack("<480h", *([3000, -3000] * 240))


def _gate_events(loud_frames: int) -> list[str]:
    state = GateState()
    events: list[str] = []
    for rms in [1000.0] * loud_frames + [0.0] * GATE_HANG_FRAMES:
        state, event = gate_step(state, rms)
        events.append(event)
    return events


def test_gate_step_thresholds_floor_and_phrase_end() -> None:
    # Threshold is 4x the tracked floor, never below 200 RMS; both sides of each boundary.
    assert gate_step(GateState(floor=60.0), 239.9)[1] == "none"
    assert gate_step(GateState(floor=60.0), 240.0)[1] == "start"
    assert gate_step(GateState(floor=10.0), 199.9)[1] == "none"
    assert gate_step(GateState(floor=10.0), 200.0)[1] == "start"

    # The floor follows the background only while idle, so a whine raises the bar.
    idle, _ = gate_step(GateState(floor=100.0), 300.0)
    assert idle.floor == pytest.approx(110.0)
    assert not idle.active
    active, _ = gate_step(GateState(floor=50.0), 1000.0)
    for _ in range(5):
        active, _ = gate_step(active, 0.0)
    assert active.floor == 50.0
    assert active.active
    assert active.silence == 5

    # Enough loud frames closes as speech; one fewer is dropped as a click or cough.
    assert _gate_events(GATE_MIN_SPEECH_FRAMES)[-1] == "end"
    assert _gate_events(GATE_MIN_SPEECH_FRAMES - 1)[-1] == "drop"
    assert _gate_events(GATE_MIN_SPEECH_FRAMES)[:-1].count("none") == (
        GATE_MIN_SPEECH_FRAMES - 1 + GATE_HANG_FRAMES - 1
    )

    # A loud frame inside the pause resets the hang counter.
    state, _ = gate_step(GateState(), 1000.0)
    for rms in [0.0] * (GATE_HANG_FRAMES - 1) + [1000.0] + [0.0] * (GATE_HANG_FRAMES - 1):
        state, event = gate_step(state, rms)
        assert event == "none"

    # Sound with no pause for the maximum phrase length is steady noise: it is dropped
    # and learned as background, so the same noise no longer opens the gate.
    state, _ = gate_step(GateState(), 300.0)
    for _ in range(GATE_MAX_FRAMES - 2):
        state, event = gate_step(state, 300.0)
        assert event == "none"
    state, event = gate_step(state, 300.0)
    assert event == "drop"
    assert state.floor == 300.0
    assert gate_step(state, 300.0)[1] == "none"
    assert gate_step(state, 1200.0)[1] == "start"

    # A long request with short breaths still reaches the cap: it is sent, not learned.
    state, _ = gate_step(GateState(), 1000.0)
    event = "none"
    while event == "none":
        loud = state.frames % 4 < 2
        state, event = gate_step(state, 1000.0 if loud else 0.0)
    assert event == "end"
    assert state.floor == GateState().floor


def test_match_wake_word() -> None:
    assert match_wake_word("Joker, lock up the F-4E.") == "lock up the F-4E."
    assert match_wake_word("Hey Joker what's my fuel") == "what's my fuel"
    assert match_wake_word("okay joker: gear down") == "gear down"
    assert match_wake_word("Choker, flaps up") is None
    assert match_wake_word("Joker.") == ""
    assert match_wake_word("lock up the joker") is None
    assert match_wake_word("Jokerman, go") is None
    assert match_wake_word("Joker's turn") is None
    assert match_wake_word("Joker\u2019s turn") is None
    assert match_wake_word("hey there") is None


def test_utterance_segmenter_preroll_and_drop() -> None:
    seg = UtteranceSegmenter()
    quiet = [struct.pack("<480h", *([i] * 480)) for i in range(1, 16)]
    for frame in quiet:
        assert seg.feed(frame) is None
    for _ in range(GATE_MIN_SPEECH_FRAMES):
        assert seg.feed(_LOUD) is None
    for _ in range(GATE_HANG_FRAMES - 1):
        assert seg.feed(_QUIET) is None
    phrase = seg.feed(_QUIET)
    assert phrase is not None
    assert len(phrase) == (PREROLL_FRAMES + GATE_MIN_SPEECH_FRAMES + GATE_HANG_FRAMES) * 960
    # Only the newest pre-roll frames are kept, oldest first.
    assert phrase[:960] == quiet[-PREROLL_FRAMES]
    assert phrase[(PREROLL_FRAMES - 1) * 960 : PREROLL_FRAMES * 960] == quiet[-1]

    # A short blip is dropped and leaves nothing buffered.
    for _ in range(GATE_MIN_SPEECH_FRAMES - 1):
        seg.feed(_LOUD)
    for _ in range(GATE_HANG_FRAMES):
        assert seg.feed(_QUIET) is None
    assert seg.buffer == bytearray()


class _WakeStream:
    def __init__(self, fail_stop: bool = False, fail_start: bool = False, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.fail_stop = fail_stop
        self.fail_start = fail_start
        self.events: list[str] = []

    def start(self) -> None:
        self.events.append("start")
        if self.fail_start:
            raise RuntimeError("device busy")

    def stop(self) -> None:
        self.events.append("stop")
        if self.fail_stop:
            raise RuntimeError("device lost")

    def close(self) -> None:
        self.events.append("close")


def _fake_sounddevice(
    monkeypatch: pytest.MonkeyPatch,
    fail_stop: bool = False,
    missing: bool = False,
    fail_start: bool = False,
) -> list[_WakeStream]:
    streams: list[_WakeStream] = []
    real_import = importlib.import_module

    def raw(**kwargs: Any) -> _WakeStream:
        streams.append(_WakeStream(fail_stop, fail_start, **kwargs))
        return streams[-1]

    def fake_import(name: str, package: str | None = None) -> Any:
        if name != "sounddevice":
            return real_import(name, package)
        if missing:
            raise ImportError(name)
        return types.SimpleNamespace(RawInputStream=raw)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    return streams


def test_continuous_capture_queue_and_stream_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_sounddevice(monkeypatch, missing=True)
    with pytest.raises(DcsctlError, match="uv sync --extra voice"):
        voice_adapter.ContinuousCapture().start()

    streams = _fake_sounddevice(monkeypatch, fail_stop=True)
    cap = voice_adapter.ContinuousCapture()
    cap.start()
    assert streams[0].kwargs["blocksize"] == 480
    assert streams[0].kwargs["samplerate"] == SAMPLE_RATE_HZ
    assert streams[0].kwargs["dtype"] == "int16"
    assert streams[0].events == ["start"]

    # The queue keeps the newest frames when the UI falls behind.
    for i in range(CAPTURE_QUEUE_FRAMES + 3):
        streams[0].kwargs["callback"](memoryview(bytes([i % 256, 0])), 1, None, None)
    frames = cap.drain()
    assert len(frames) == CAPTURE_QUEUE_FRAMES
    assert frames[0] == bytes([3, 0])
    assert cap.drain() == []

    # A device error on stop still closes the stream.
    with pytest.raises(RuntimeError, match="device lost"):
        cap.stop()
    assert streams[0].events == ["start", "stop", "close"]
    cap.stop()


def test_wake_listener_defaults_and_follow_up(monkeypatch: pytest.MonkeyPatch) -> None:
    listener = voice_adapter.WakeListener()
    assert isinstance(listener.capture, voice_adapter.ContinuousCapture)
    assert isinstance(listener.transcriber, voice_adapter.FasterWhisperTranscriber)

    streams = _fake_sounddevice(monkeypatch)
    cap = voice_adapter.ContinuousCapture()
    words = _FakeTranscriber(" what is my fuel ")
    listener = voice_adapter.WakeListener(cap, words)
    cap._on_audio(_LOUD, 480, None, None)
    assert listener.poll() == []  # Not listening: queued audio is left alone.
    listener.start()
    listener.start()
    assert len(streams) == 1
    assert listener.transcribe(b"pcm", "tiny.en", False) == ("what is my fuel", None)
    assert listener.transcribe(b"pcm", "tiny.en", True) == ("what is my fuel", "what is my fuel")
    assert words.calls[-1] == (b"pcm", "tiny.en")
    listener.stop()
    listener.stop()
    assert not listener.running
    assert streams[0].events == ["start", "stop", "close"]

    # After a wake word, a phrase that repeats it still has it stripped.
    repeat = voice_adapter.WakeListener(cap, _FakeTranscriber("Joker, gear down"))
    assert repeat.transcribe(b"", "base.en", True) == ("Joker, gear down", "gear down")

    # A stream that opened but failed to start is still closed on stop.
    streams = _fake_sounddevice(monkeypatch, fail_start=True)
    with pytest.raises(RuntimeError, match="device busy"):
        listener.start()
    assert not _listening_flag(listener)
    listener.stop()
    assert streams[0].events == ["start", "stop", "close"]


def _listening_flag(listener: voice_adapter.WakeListener) -> bool:
    return listener.running


class _ScriptedTranscriber:
    def __init__(self) -> None:
        self.script: list[str | Exception] = []

    def transcribe(self, _pcm16: bytes, _model: VoiceModel) -> str:
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _listening(window: chat_ui.ChatWindow) -> bool:
    return window.wake.running


def _run_now(fn: Any, *args: Any) -> Future[Any]:
    future: Future[Any] = Future()
    try:
        future.set_result(fn(*args))
    except Exception as exc:
        future.set_exception(exc)
    return future


def _say(
    window: chat_ui.ChatWindow, cap: voice_adapter.ContinuousCapture, text: str | Exception
) -> None:
    script = window.wake.transcriber
    assert isinstance(script, _ScriptedTranscriber)
    script.script.append(text)
    for frame in [_QUIET] * 2 + [_LOUD] * GATE_MIN_SPEECH_FRAMES + [_QUIET] * GATE_HANG_FRAMES:
        cap._on_audio(frame, 480, None, None)
    window._poll_wake()  # Segments the phrase and submits it.
    window._poll_wake()  # Collects the finished transcription.


def _wake_window(
    voice_window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> tuple[
    chat_ui.ChatWindow,
    voice_adapter.ContinuousCapture,
    list[_WakeStream],
    MagicMock,
    MagicMock,
    MagicMock,
]:
    streams = _fake_sounddevice(monkeypatch)
    cap = voice_adapter.ContinuousCapture()
    voice_window.store.save_settings(ChatSettings(voice_mode="wake"))
    window = chat_ui.ChatWindow(
        voice_window.store,
        None,
        voice=voice_window.voice,
        wake=voice_adapter.WakeListener(cap, _ScriptedTranscriber()),
    )
    status = MagicMock()
    window.status = status
    submit = MagicMock()
    monkeypatch.setattr(window, "_submit", submit)
    pool = MagicMock()
    pool.submit.side_effect = _run_now
    window.pool = pool
    assert _listening(window)
    assert len(streams) == 1
    return window, cap, streams, status, submit, pool


def test_chat_window_wake_word_results_and_follow_up(
    voice_window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, cap, _streams, status, submit, _pool = _wake_window(voice_window, monkeypatch)
    _say(window, cap, "the weather is nice")
    status.set.assert_called_with("Heard (no wake word): the weather is nice")
    submit.assert_not_called()

    # A bare wake word opens a follow-up window that a blank noise burst does not use up.
    _say(window, cap, "Joker.")
    status.set.assert_called_with("Joker is listening: say your command.")
    _say(window, cap, "[BLANK_AUDIO]")
    _say(window, cap, "gear down")
    submit.assert_called_with(window.active, "gear down")
    _say(window, cap, "flaps up")  # The window closes once a command arrives.
    status.set.assert_called_with("Heard (no wake word): flaps up")

    # Repeating the wake word inside the window still strips it.
    _say(window, cap, "Joker.")
    _say(window, cap, "Joker, lock up the F-4E.")
    submit.assert_called_with(window.active, "lock up the F-4E.")
    status.reset_mock()
    _say(window, cap, "[BLANK_AUDIO]")
    status.set.assert_not_called()
    _say(window, cap, RuntimeError("model load failed"))
    status.set.assert_called_with("Voice unavailable: model load failed")

    # An unanswered window expires and the status line says so.
    _say(window, cap, "Joker.")
    window.follow_up_until = time.monotonic() - 0.1
    window._poll_wake()
    status.set.assert_called_with(chat_ui.WAKE_READY_STATUS)
    assert window.follow_up_until == 0.0
    window._close()


def test_chat_window_wake_word_shares_the_microphone(
    voice_window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, cap, streams, _status, submit, pool = _wake_window(voice_window, monkeypatch)
    # Joker's spoken reply (no wake word) is ignored while the wake word stays hot.
    window.tts_job = Future()
    _say(window, cap, "unused")
    assert not submit.called
    assert not window.wake_pending
    window.tts_job.set_result("")

    # Push-to-talk frees the microphone, then wake listening resumes after the transcript.
    window._voice_start()
    assert not _listening(window)
    assert streams[0].events[-1] == "close"
    window._voice_stop()
    window._poll_voice()
    submit.assert_called_with(window.active, "gear down")
    assert _listening(window)
    assert len(streams) == 2
    assert streams[1].events == ["start"]

    # While one phrase transcribes, at most two more wait.
    pool.submit.side_effect = lambda *_args: Future()
    calls = pool.submit.call_count
    for _ in range(3):
        for frame in [_LOUD] * GATE_MIN_SPEECH_FRAMES + [_QUIET] * GATE_HANG_FRAMES:
            cap._on_audio(frame, 480, None, None)
    window._poll_wake()
    window._poll_wake()
    assert pool.submit.call_count == calls + 1
    assert len(window.wake_pending) == 1

    # Switching to push-to-talk closes the mic and drops queued and in-flight wake work.
    window.follow_up_until = time.monotonic() + 5
    window.store.save_settings(ChatSettings(voice_mode="ptt"))
    window._sync_wake()
    assert not _listening(window)
    assert not window.wake_pending
    assert window.wake_job is None
    assert window.follow_up_until == 0.0
    assert streams[1].events[-1] == "close"
    window._close()


def test_chat_window_wake_start_error_and_settings_save(
    voice_window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_sounddevice(monkeypatch, missing=True)
    voice_window.store.save_settings(ChatSettings(voice_mode="wake"))
    voice_window._sync_wake()
    voice_window.status.set.assert_called_with(  # type: ignore[attr-defined]
        f"Wake word unavailable: {voice_adapter.VOICE_INSTALL_HINT}"
    )
    assert not _listening(voice_window)

    # Push-to-talk owns the mic: wake mode waits until the recording finishes.
    streams = _fake_sounddevice(monkeypatch)
    voice_window.voice_job = Future()
    voice_window._sync_wake()
    assert voice_window.wake_paused
    assert not streams
    voice_window.voice_job = None
    voice_window.wake_paused = False

    # Choosing the wake-word label in Settings saves "wake" and opens the microphone.
    streams = _fake_sounddevice(monkeypatch)
    voice_window.store.save_settings(ChatSettings())
    wake_label = chat_ui.VOICE_MODE_LABELS["wake"]
    values = iter(
        [
            "openrouter",
            "catalogue",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            wake_label,
            "af_heart",
            "F8",
            "base.en",
            "auto",
            "intercom",
            "1.0",
            "1.2",
            "",
            "18",
            "12",
            "Joy0:Btn30",
            "Joy0:Btn29",
        ]
    )
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kwargs: MagicMock(get=MagicMock(return_value=next(values)))
    )
    entries = [MagicMock() for _ in range(3)]
    for entry, text in zip(entries, ["openrouter/free", "", ""], strict=True):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
    button = MagicMock()
    monkeypatch.setattr(ttk, "Button", button)
    voice_window._settings()
    button.call_args.kwargs["command"]()
    assert voice_window.store.settings().voice_mode == "wake"
    assert _listening(voice_window)
    assert streams[0].events == ["start"]
    voice_window.status.set.assert_called_with(  # type: ignore[attr-defined]
        "Always listening: say 'Joker' then your command."
    )
    voice_window._sync_wake()  # Already listening: no second stream.
    assert len(streams) == 1
    voice_window._close()
    assert streams[0].events[-1] == "close"
