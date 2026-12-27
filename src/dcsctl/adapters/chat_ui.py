# SPDX-License-Identifier: GPL-3.0-or-later
"""Small Tk desktop companion. Network/model work stays off the Tk event loop."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
import time
import tkinter as tk
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from dcsctl import reply_presentation_flow
from dcsctl.adapters import command_completion, credentials, sim_registry, trace_store
from dcsctl.adapters.app_icon import apply_dark_titlebar, prepare_taskbar, set_window_icon
from dcsctl.adapters.auto_cms import AutoCmsController
from dcsctl.adapters.chat_backend import NativeMailbox, detected_module, respond
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.flight_engineer import FlightEngineerController
from dcsctl.adapters.tts import TTS_VOICES, SpeechQueue, create_speech_backend
from dcsctl.adapters.ui_tokens import FONT, THEMES
from dcsctl.adapters.voice import VoiceController, WakeListener
from dcsctl.core.aircraft_modules import MODULES
from dcsctl.core.assists import AssistDecision
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.flight_engineer import EngineAssistDecision
from dcsctl.core.hud_banner import HudTone
from dcsctl.core.tts import SpeechPriority
from dcsctl.core.voice import (
    FOLLOW_UP_SECONDS,
    JOY_PTT_PRESETS,
    PTT_KEYS,
    VOICE_MODELS,
    UtteranceSegmenter,
    parse_joy_ptt,
)

WAKE_READY_STATUS = "Always listening: say 'Joker' then your command."
TTS_ECHO_COOLDOWN_S = 0.8
VOICE_MODE_LABELS = {
    "ptt": "Push-to-talk (hold the key below)",
    "wake": "Wake word 'Joker' (always listening)",
}
CONFIRM_MODE_LABELS = {
    True: "Repeat-call guard (eject x3; fox 2/3, pickle, jettison x2)",
    False: "Single-call eager (execute destructive & weapon release on 1 call)",
}


def _style_window_chrome(window: tk.Tk | tk.Toplevel, colors: dict[str, str]) -> None:
    window.configure(background=colors["strata-bg"])
    apply_dark_titlebar(
        window,
        colors["strata-bg"],
        colors["strata-layer-01"],
        colors["strata-text-primary"],
    )


def _write_hud_wire(mailbox: NativeMailbox | None, wire: str) -> None:
    if not mailbox:
        return
    with contextlib.suppress(OSError, ValueError):
        mailbox.folder.mkdir(parents=True, exist_ok=True)
        temporary = mailbox.folder / "hud-banner.tmp"
        temporary.write_text(wire, encoding="utf-8", newline="\n")
        temporary.replace(mailbox.folder / "hud-banner.txt")


def _emit_assist_alert(
    win: ChatWindow,
    title: str,
    callout: str,
    *,
    ttl: int = 4,
    update_status: bool = True,
) -> None:
    win._publish_hud("warn", title, callout, ttl=ttl)
    if update_status:
        win.status.set(callout)
    if win.store.settings().voice_tts_enabled:
        win._speak(callout, priority="urgent")


def _poll_assist_job[AssistResultT](
    win: ChatWindow,
    job_attr: str,
    on_result: Callable[[AssistResultT], None],
    should_run: Callable[[ChatSettings], bool],
    worker: Callable[[ChatSettings, threading.Event], AssistResultT | None],
) -> None:
    job: Future[AssistResultT | None] | None = getattr(win, job_attr)
    if job is not None:
        if not job.done():
            return
        setattr(win, job_attr, None)
        with contextlib.suppress(Exception):
            decision = job.result()
            if decision is not None:
                on_result(decision)
    settings = win.store.settings()
    if should_run(settings) and settings.commands_enabled and not win.stop.is_set():
        setattr(win, job_attr, win.assist_pool.submit(worker, settings, win.stop))


class ChatWindow:
    def __init__(  # noqa: PLR0913, PLR0915, PLR0917 - explicit window state
        self,
        store: ChatStore,
        dcs_dir: Path | None,
        voice: VoiceController | None = None,
        speech: SpeechQueue | None = None,
        wake: WakeListener | None = None,
        auto_cms: AutoCmsController | None = None,
        flight_engineer: FlightEngineerController | None = None,
    ) -> None:
        self.store = store
        store.save_settings(store.settings().model_copy(update={"router": "catalogue"}))
        if dcs_dir is not None:
            store.save_settings(store.settings().model_copy(update={"dcs_dir": str(dcs_dir)}))
        prepare_taskbar()
        self.root = tk.Tk()
        self.icon = set_window_icon(self.root)
        self.root.title("Joker 2")
        self.root.geometry("760x540")
        self.root.minsize(540, 350)
        self.api_key = credentials.load(store.path.parent)
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.tts_pool = ThreadPoolExecutor(max_workers=1)
        self.assist_pool = ThreadPoolExecutor(max_workers=1)
        self.stop = threading.Event()
        self.jobs: list[tuple[Future[str], str, str | None]] = []
        self._job_mailboxes: dict[Future[str], NativeMailbox | None] = {}
        self.progress_message = ""
        self.completion_job: Future[str] | None = None
        self.completion_request = ""
        self.native_completion_request = ""
        self.completion_source = ""
        self.suggestions: tuple[str, ...] = ()
        init_settings = store.settings()
        self.voice = voice or VoiceController()
        self.speech = speech or SpeechQueue(
            backend=create_speech_backend(
                init_settings.voice_tts_voice,
                radio_effect=init_settings.voice_tts_radio_filter,
            )
        )
        self.speech.set_muted(not init_settings.voice_tts_enabled)
        self.auto_cms = auto_cms or AutoCmsController()
        self.cms_job: Future[AssistDecision | None] | None = None
        self.flight_engineer = flight_engineer or FlightEngineerController()
        self.eng_job: Future[EngineAssistDecision | None] | None = None
        self.voice_job: Future[str] | None = None
        self.wake = wake or WakeListener(transcriber=self.voice.transcriber)
        self.wake_job: Future[tuple[str, str | None]] | None = None
        self.wake_pending: deque[tuple[bytes, float]] = deque(maxlen=2)
        self.wake_paused = False
        self.follow_up_since = 0.0
        self.follow_up_until = 0.0
        self.tts_job: Future[str] | None = None
        self._tts_was_speaking = False
        self._tts_echo_until = 0.0
        self.voice_label = tk.StringVar(value="Mic")
        self.tts_label = tk.StringVar()
        self.confirm_label = tk.StringVar()
        self._sync_toggle_labels(init_settings)
        profile = dcs_dir or (Path(store.settings().dcs_dir) if store.settings().dcs_dir else None)
        self.mailbox = NativeMailbox(profile) if profile else None
        self._hud_seq = 0
        self.native_chat: str | None = None
        self.chat_ids: list[str] = []
        self.active = ""
        self.colors = THEMES["dark"]
        self._layout()
        self._apply_theme("dark")
        self._refresh()
        if self.chat_ids:
            self.active = self.chat_ids[0]
        else:
            self.active = self.store.new_chat()
        self._refresh()
        self._render()
        self._sync_wake()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Escape>", lambda _event: self.root.iconify())
        self.root.after(400, self._poll)
        self.root.after(80, self._poll_voice)

    def _layout(self) -> None:
        sidebar = ttk.Frame(self.root, padding=8)
        sidebar.pack(side="left", fill="y")
        ttk.Button(sidebar, text="+ New chat", command=self._new).pack(fill="x")
        self.history = tk.Listbox(sidebar, width=23, exportselection=False)
        self.history.pack(fill="both", expand=True, pady=8)
        self.history.bind("<<ListboxSelect>>", self._select)
        ttk.Button(sidebar, text="Delete chat", command=self._delete).pack(fill="x")
        ttk.Button(
            sidebar, textvariable=self.confirm_label, command=self._toggle_confirm_mode
        ).pack(fill="x", pady=(6, 0))
        ttk.Button(sidebar, text="Settings", command=self._settings).pack(fill="x", pady=6)
        main = ttk.Frame(self.root, padding=8)
        main.pack(side="right", fill="both", expand=True)
        ttk.Label(main, text="Joker 2", font=(FONT, 15, "bold")).pack(anchor="w")
        ttk.Label(
            main,
            text="/workflow · /bindings · /commands · /<control> · /telemetry <topic> · /cancel",
            wraplength=450,
        ).pack(anchor="w", pady=(2, 8))
        self.transcript = scrolledtext.ScrolledText(
            main, wrap="word", state="disabled", font=(FONT, 10), padx=12, pady=12
        )
        self.aircraft_status = tk.StringVar(value=detected_module(self.store.settings().dcs_dir))
        ttk.Label(main, textvariable=self.aircraft_status, wraplength=460).pack(anchor="w")
        self.status = tk.StringVar(value=self._ready_status())
        bottom = ttk.Frame(main)
        bottom.pack(side="bottom", fill="x")
        self.entry = ttk.Entry(bottom)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _event: self._send())
        self.entry.bind("<Tab>", self._complete_entry)
        self.completion_hint = tk.StringVar(value="")
        self.completion_label = ttk.Label(
            main,
            textvariable=self.completion_hint,
            foreground=self.colors["strata-text-secondary"],
            wraplength=460,
        )
        self.completion_label.pack(side="bottom", fill="x")
        ttk.Button(bottom, text="Send", command=self._send).pack(side="right", padx=(6, 0))
        self.mic_button = ttk.Button(bottom, textvariable=self.voice_label)
        self.mic_button.pack(side="right", padx=(6, 0))
        self.mic_button.bind("<ButtonPress-1>", lambda _event: self._voice_start())
        self.mic_button.bind("<ButtonRelease-1>", lambda _event: self._voice_stop())
        self.tts_button = ttk.Button(bottom, textvariable=self.tts_label, command=self._toggle_tts)
        self.tts_button.pack(side="right", padx=(6, 0))
        ttk.Label(main, textvariable=self.status, wraplength=460).pack(
            side="bottom", fill="x", pady=6
        )
        self.transcript.pack(fill="both", expand=True)

    def _apply_theme(self, theme: str) -> None:
        self.colors = THEMES[theme]
        colors = self.colors
        _style_window_chrome(self.root, colors)
        self.root.option_add("*Font", (FONT, 10))
        self.root.option_add("*TCombobox*Listbox.background", colors["strata-layer-01"])
        self.root.option_add("*TCombobox*Listbox.foreground", colors["strata-text-primary"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", colors["strata-info"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", colors["strata-text-primary"])
        style = ttk.Style(self.root)
        style.theme_use("clam")
        flat_border = {
            "bordercolor": colors["strata-layer-01"],
            "lightcolor": colors["strata-layer-01"],
            "darkcolor": colors["strata-layer-01"],
        }
        style.configure(
            ".",
            background=colors["strata-bg"],
            foreground=colors["strata-text-primary"],
            focuscolor=colors["strata-info"],
            troughcolor=colors["strata-bg"],
            font=(FONT, 10),
            **flat_border,
        )
        style.configure("TFrame", background=colors["strata-bg"])
        style.configure(
            "TLabel",
            background=colors["strata-bg"],
            foreground=colors["strata-text-primary"],
        )
        style.configure("TLabelframe", background=colors["strata-bg"], **flat_border)
        style.configure(
            "TLabelframe.Label",
            background=colors["strata-bg"],
            foreground=colors["strata-text-secondary"],
        )
        style.configure(
            "TButton",
            background=colors["strata-layer-01"],
            foreground=colors["strata-text-primary"],
            focuscolor=colors["strata-info"],
            **flat_border,
        )
        style.map(
            "TButton",
            background=[("active", colors["strata-bg"]), ("pressed", colors["strata-bg"])],
            foreground=[("active", colors["strata-text-primary"])],
        )
        style.configure(
            "TCheckbutton",
            background=colors["strata-bg"],
            foreground=colors["strata-text-primary"],
            indicatorbackground=colors["strata-layer-01"],
            indicatorforeground=colors["strata-info"],
            focuscolor=colors["strata-bg"],
        )
        style.map("TCheckbutton", background=[("active", colors["strata-bg"])])
        style.configure(
            "TEntry",
            fieldbackground=colors["strata-layer-01"],
            foreground=colors["strata-text-primary"],
            insertcolor=colors["strata-text-primary"],
            **flat_border,
        )
        style.configure(
            "TCombobox",
            fieldbackground=colors["strata-layer-01"],
            background=colors["strata-layer-01"],
            foreground=colors["strata-text-primary"],
            arrowcolor=colors["strata-text-secondary"],
            **flat_border,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", colors["strata-layer-01"])],
            selectbackground=[("readonly", colors["strata-layer-01"])],
            selectforeground=[("readonly", colors["strata-text-primary"])],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=colors["strata-layer-01"],
            troughcolor=colors["strata-bg"],
            bordercolor=colors["strata-bg"],
            lightcolor=colors["strata-layer-01"],
            darkcolor=colors["strata-layer-01"],
            arrowcolor=colors["strata-text-secondary"],
        )
        self.transcript.configure(
            background=colors["strata-bg"],
            foreground=colors["strata-text-primary"],
            insertbackground=colors["strata-text-primary"],
            font=(FONT, 10),
        )
        self.transcript.configure(
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=colors["strata-layer-01"],
            highlightcolor=colors["strata-info"],
        )
        with contextlib.suppress(AttributeError, tk.TclError):
            self.transcript.vbar.configure(
                background=colors["strata-layer-01"],
                troughcolor=colors["strata-bg"],
                activebackground=colors["strata-text-secondary"],
                borderwidth=0,
                highlightthickness=0,
            )
        self.completion_label.configure(foreground=colors["strata-text-secondary"])
        self.history.configure(
            background=colors["strata-layer-01"],
            foreground=colors["strata-text-primary"],
            selectbackground=colors["strata-info"],
            selectforeground=colors["strata-text-primary"],
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=colors["strata-layer-01"],
            highlightcolor=colors["strata-info"],
        )

    def _refresh(self) -> None:
        chats = self.store.chats()
        self.chat_ids = [row["id"] for row in chats]
        self.history.delete(0, "end")
        for row in chats:
            self.history.insert("end", row["title"])
        if self.active in self.chat_ids:
            self.history.selection_set(self.chat_ids.index(self.active))

    def _ready_status(self) -> str:
        settings = self.store.settings()
        if settings.router == "relay":
            return "Ready · supervised relay; the assistant must monitor pending requests."
        local = " · LFM" if settings.local_interpreter == "lfm" else ""
        source = credentials.status(self.store.path.parent)["source"]
        if self.api_key:
            tag = f" ({source})" if source in ("environment", "saved") else ""
            cloud = f"OpenRouter ready{tag}"
        else:
            cloud = "set OPENROUTER_API_KEY or save a key"
        return f"Ready · /workflow · /commands · /bindings · /telemetry{local} · {cloud}."

    def _render(self) -> None:
        self.transcript.configure(state="normal")
        for tag, color in (
            ("user", self.colors["strata-info"]),
            ("assistant", self.colors["strata-success"]),
            ("debug", self.colors["strata-warning"]),
        ):
            self.transcript.tag_configure(tag, foreground=color)
        self.transcript.delete("1.0", "end")
        for message in self.store.messages(self.active):
            self.transcript.insert("end", f"{message['role'].title()}\n", message["role"])
            for line in message["text"].splitlines():
                tag = "debug" if line.startswith("[Debug]") else message["role"]
                self.transcript.insert("end", line + "\n", tag)
            self.transcript.insert("end", "\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _select(self, _event: tk.Event[tk.Listbox]) -> None:
        selected = self.history.curselection()  # type: ignore[no-untyped-call]
        if selected:
            self.active = self.chat_ids[selected[0]]
            self._render()

    def _new(self) -> None:
        try:
            self.active = self.store.new_chat()
            self._refresh()
            self._render()
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(str(exc))

    def _delete(self) -> None:
        if any(chat == self.active for _, chat, _ in self.jobs):
            self.status.set("Wait for this chat's pending reply before deleting it.")
            return
        if messagebox.askyesno(
            "Delete history", "Delete this local chat history?", parent=self.root
        ):
            self.store.delete(self.active)
            if self.native_chat == self.active:
                self.native_chat = None
            self.active = ""
            self._refresh()
            if self.chat_ids:
                self.active = self.chat_ids[0]
            else:
                self.active = self.store.new_chat()
            self._refresh()
            self._render()

    def _set_progress(self, message: str) -> None:
        self.progress_message = message

    def _submit(self, chat: str, text: str, native_id: str | None = None) -> None:
        self.store.append(chat, "user", text)
        self.progress_message = ""
        future = self.pool.submit(
            respond,
            self.store,
            chat,
            text,
            self.stop,
            self.api_key,
            on_progress=self._set_progress,
        )
        self.jobs.append((future, chat, native_id))
        self._job_mailboxes[future] = self.mailbox
        self.status.set("Pending · processing local command or chat…")
        self._refresh()
        self._render()

    def _send(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        if any(chat == self.active for _, chat, _ in self.jobs) or len(self.jobs) >= 2:
            self.status.set("Wait for the pending reply before sending another message.")
            return
        try:
            self._submit(self.active, text)
            self.entry.delete(0, "end")
            self.entry.focus_set()
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(str(exc))

    def _next_hud_id(self) -> str:
        self._hud_seq += 1
        return f"{int(time.time())}-{self._hud_seq}"

    def _publish_hud(self, tone: HudTone, title: str, body: str, ttl: int = 8) -> None:
        if not self.mailbox:
            return
        with contextlib.suppress(OSError, ValueError):
            self.mailbox.write_hud(self._next_hud_id(), ttl, tone, title, body)

    def _voice_start(self) -> None:
        if self.voice_job is not None or self.voice.state != "idle":
            return
        if self.wake.running:  # Free the microphone; some devices allow one input stream.
            self._drop_wake()
            self.wake_paused = True
        try:
            self.voice.start_listening()
        except Exception as exc:  # UI boundary: PortAudio errors are not OSError subclasses.
            self.status.set(str(exc))
            return
        self.voice_label.set("Listening…")
        self.status.set("Listening… release PTT to transcribe.")
        self._publish_hud("listening", "JOKER · MIC LIVE", "Listening... release PTT.", ttl=30)

    def _voice_stop(self) -> None:
        if self.voice.state != "listening":
            return
        try:
            pcm16 = self.voice.stop_listening()
        except (DcsctlError, OSError, RuntimeError) as exc:
            self.voice_label.set("Mic")
            self.status.set(str(exc))
            return
        if not pcm16:
            self.voice_label.set("Mic")
            self.status.set("No speech detected.")
            self._publish_hud("warn", "JOKER · MIC", "No speech detected.", ttl=3)
            return
        model = self.store.settings().voice_model
        self.voice_label.set("Transcribing…")
        self.status.set("Transcribing voice…")
        self._publish_hud("thinking", "JOKER · TRANSCRIBING", "Transcribing voice...", ttl=15)
        self.voice_job = self.pool.submit(self.voice.transcribe, pcm16, model)

    def _sync_toggle_labels(self, settings: ChatSettings) -> None:
        self.tts_label.set("TTS: On" if settings.voice_tts_enabled else "TTS: Off")
        self.confirm_label.set("Guard: Repeat" if settings.confirm_destructive else "Guard: Eager")

    def _set_tts_enabled(self, enabled: bool, status_msg: str) -> None:
        updated = self.store.settings().model_copy(update={"voice_tts_enabled": enabled})
        self.store.save_settings(updated)
        self.speech.set_muted(not enabled)
        self._sync_toggle_labels(updated)
        self.status.set(status_msg)

    def _toggle_tts(self) -> None:
        enabled = not self.store.settings().voice_tts_enabled
        self._set_tts_enabled(
            enabled, "TTS readback enabled." if enabled else "TTS readback muted."
        )

    def _toggle_confirm_mode(self) -> None:
        repeat_guard = not self.store.settings().confirm_destructive
        updated = self.store.settings().model_copy(update={"confirm_destructive": repeat_guard})
        self.store.save_settings(updated)
        self._sync_toggle_labels(updated)
        self.status.set(
            "Guard mode: repeat-call (eject x3; fox 2/3, pickle, jettison x2)."
            if repeat_guard
            else "Guard mode: single-call eager (no repeat required)."
        )

    def _deliver_transcript(self, text: str) -> None:
        if not text:
            self.status.set("No speech detected.")
            return
        low = text.strip().lower().rstrip(".!?")
        if low in ("quiet", "/quiet"):
            self._set_tts_enabled(False, "TTS muted (say 'resume' to unmute).")
            return
        if low in ("resume", "/resume"):
            self._set_tts_enabled(True, "TTS resumed.")
            return
        settings = self.store.settings()
        busy = any(chat == self.active for _, chat, _ in self.jobs) or len(self.jobs) >= 2
        if settings.voice_auto_send and not busy:
            try:
                self._publish_hud("thinking", "YOU", text, ttl=20)
                self._submit(self.active, text)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.status.set(str(exc))
            return
        existing = self.entry.get().strip()
        combined = f"{existing} {text}".strip() if existing else text
        self.entry.delete(0, "end")
        self.entry.insert(0, combined)
        self.entry.focus_set()
        self.status.set("Voice transcribed to input box; press Enter to send.")

    def _poll_voice(self) -> None:
        if self.voice_job is not None and self.voice_job.done():
            job = self.voice_job
            self.voice_job = None
            self.voice_label.set("Mic")
            try:
                text = job.result()
            except Exception as exc:  # UI boundary: display worker failure, keep event loop alive.
                self.status.set(f"Voice unavailable: {exc}")
            else:
                self._deliver_transcript(text)
        self._poll_wake()
        action = self.voice.poll_ptt(self.store.settings().voice_ptt_key)
        if action == "start":
            self._voice_start()
        elif action == "stop":
            self._voice_stop()
        if self.wake_paused and self.voice.state == "idle" and self.voice_job is None:
            self.wake_paused = False
            self._sync_wake(announce=False)
        if not self.stop.is_set():
            self.root.after(80, self._poll_voice)

    def _drop_wake(self) -> None:
        try:
            with contextlib.suppress(Exception):
                self.wake.stop()
        finally:
            self.wake_pending.clear()
            if self.wake_job is not None:
                self.wake_job.cancel()
            self.wake_job = None
            self.follow_up_since = 0.0
            self.follow_up_until = 0.0

    def _sync_wake(self, *, announce: bool = True) -> None:
        if self.store.settings().voice_mode != "wake":
            self._drop_wake()
            return
        if self.wake.running:
            return
        if self.voice.state != "idle" or self.voice_job is not None:
            self.wake_paused = True  # Push-to-talk owns the mic; resume when it finishes.
            return
        try:
            self.wake.start()
        except Exception as exc:  # UI boundary: PortAudio errors are not OSError subclasses.
            self.wake.stop()
            self.status.set(f"Wake word unavailable: {exc}")
            return
        if announce:
            self.status.set(WAKE_READY_STATUS)

    def _poll_wake(self) -> None:
        if self.wake_job is not None and self.wake_job.done():
            job = self.wake_job
            self.wake_job = None
            try:
                heard, command = job.result()
            except Exception as exc:  # UI boundary: display worker failure, keep event loop alive.
                self.status.set(f"Voice unavailable: {exc}")
            else:
                self._wake_result(heard, command)
        now = time.monotonic()
        if self.follow_up_until and now >= self.follow_up_until and not self.wake_pending:
            self.follow_up_since = 0.0
            self.follow_up_until = 0.0
            self.status.set(WAKE_READY_STATUS)
        speaking = self.tts_job is not None and not self.tts_job.done()
        if speaking:
            self._tts_was_speaking = True
        elif self._tts_was_speaking and self.tts_job is not None:
            self._tts_was_speaking = False
            spoken = ""
            with contextlib.suppress(Exception):
                spoken = self.tts_job.result()
            if spoken:
                self._tts_echo_until = now + TTS_ECHO_COOLDOWN_S
        utterances = self.wake.poll()
        if speaking or now < self._tts_echo_until:
            # Flush partial mic speech buffered during TTS playback or echo cooldown.
            self.wake.segmenter = UtteranceSegmenter()
        else:
            for utt in utterances:
                self.wake_pending.append((utt, now))
        if self.wake_job is not None or not self.wake_pending:
            return
        pcm, captured_at = self.wake_pending.popleft()
        follow_up = self.follow_up_since <= captured_at < self.follow_up_until
        self.wake_job = self.pool.submit(
            self.wake.transcribe,
            pcm,
            self.store.settings().voice_model,
            follow_up,
        )

    def _wake_result(self, heard: str, command: str | None) -> None:
        if command is None:
            if heard:
                self.status.set(f"Heard (no wake word): {heard}")
            return
        if not command:
            now = time.monotonic()
            self.follow_up_since = now
            self.follow_up_until = now + FOLLOW_UP_SECONDS
            self.status.set("Joker is listening: say your command.")
            self._publish_hud("listening", "JOKER · LISTENING", "Go ahead.", ttl=6)
            return
        self.follow_up_since = 0.0
        self.follow_up_until = 0.0
        self._deliver_transcript(command)

    def _speak(self, text: str, *, priority: SpeechPriority = "routine") -> None:
        if self.speech.enqueue(text, priority=priority) > 0:
            self._tts_was_speaking = True
            self.tts_job = self.tts_pool.submit(self.speech.speak_next)

    def _poll(self) -> None:
        self.aircraft_status.set(detected_module(self.store.settings().dcs_dir))
        wrote_native_hud = False
        for job in self.jobs[:]:
            future, chat, native_id = job
            if not future.done():
                if self.progress_message:
                    self.status.set(f"Pending · {self.progress_message}")
                continue
            self.progress_message = ""
            try:
                text = future.result()
            except Exception as exc:  # UI boundary: display worker failure, keep event loop alive.
                text = f"Unavailable: {type(exc).__name__}: {exc}"
            job_mailbox = self._job_mailboxes.pop(future, self.mailbox)
            try:
                self.store.append(chat, "assistant", text[:8000])
                same_mailbox = job_mailbox is self.mailbox or (
                    job_mailbox is not None
                    and self.mailbox is not None
                    and job_mailbox.folder.resolve() == self.mailbox.folder.resolve()
                )
                if native_id and job_mailbox:
                    job_mailbox.write(native_id, text)
                pres = reply_presentation_flow(native_id or self._next_hud_id(), 8, "JOKER", text)
                if same_mailbox and (native_id or not wrote_native_hud):
                    _write_hud_wire(self.mailbox, pres.hud_wire)
                    if native_id:
                        wrote_native_hud = True
                if self.store.settings().voice_tts_enabled:
                    self._speak(pres.spoken_text)
                self.status.set("Reply received." if not text.startswith("Unavailable:") else text)
            except Exception as exc:  # UI boundary: storage failures must not kill polling.
                self.status.set(f"Could not save reply: {exc}")
            self.jobs.remove(job)
            self._render()
        self._poll_native()
        self._poll_auto_cms()
        self._poll_flight_engineer()
        self._poll_completion()
        self.root.after(400, self._poll)

    def _poll_auto_cms(self) -> None:
        _poll_assist_job(
            self,
            "cms_job",
            self._handle_cms_decision,
            lambda s: (
                s.auto_countermeasures
                and (self.mailbox is not None or any(sim != "dcs" for sim in s.enabled_sims))
            ),
            self.auto_cms.step,
        )

    def _handle_cms_decision(self, decision: AssistDecision) -> None:
        if decision.callout:
            _emit_assist_alert(self, "JOKER · CMS", decision.callout, ttl=4)
        if decision.bingo_alert:
            _emit_assist_alert(
                self,
                "JOKER · BINGO CMS",
                decision.bingo_alert,
                ttl=6,
                update_status=not decision.callout,
            )

    def _poll_flight_engineer(self) -> None:
        def _on_eng(decision: EngineAssistDecision) -> None:
            if decision.callout:
                _emit_assist_alert(self, "JOKER · ENG", decision.callout, ttl=4)

        _poll_assist_job(
            self,
            "eng_job",
            _on_eng,
            lambda s: (
                s.auto_engine_management and (self.mailbox is not None or "bms" in s.enabled_sims)
            ),
            self.flight_engineer.step,
        )

    def _complete_entry(self, _event: tk.Event[tk.Entry]) -> str:
        if self.suggestions and self.suggestions[0].startswith(self.entry.get().lower()):
            self.entry.delete(0, "end")
            self.entry.insert(0, self.suggestions[0])
        return "break"

    def _poll_completion(self) -> None:
        try:
            self._completion_work()
        except (ValueError, OSError, sqlite3.Error, DcsctlError):
            self.completion_job = None
            self.suggestions = ()
            self.completion_hint.set("")

    def _completion_work(self) -> None:
        if self.completion_job:
            if not self.completion_job.done():
                return
            result = self.completion_job.result()
            self.completion_job = None
            if self.completion_source == "native" and self.mailbox:
                temporary = self.mailbox.folder / "complete-response.tmp"
                temporary.write_text(result, encoding="utf-8")
                temporary.replace(self.mailbox.folder / "complete-response.txt")
            elif self.completion_source == self.active:
                self.suggestions = tuple(result.splitlines())
                self.completion_hint.set(
                    "   ·   ".join(self.suggestions) + "  [Tab]" if result else ""
                )
        request = self.mailbox.folder / "complete-request.txt" if self.mailbox else None
        if request and request.is_file():
            wire = request.read_text(encoding="utf-8")[:4066]
            if wire != self.native_completion_request:
                self.native_completion_request, self.completion_source = wire, "native"
                self.completion_job = self.pool.submit(
                    command_completion.native, self.store, self.native_chat or "", wire
                )
                return
        text = self.entry.get()
        if not text:
            self.suggestions = ()
            self.completion_hint.set("")
        signature = self.active + ":" + text
        if not text or signature == self.completion_request:
            return
        self.completion_request, self.completion_source = signature, self.active
        self.completion_job = self.pool.submit(self._suggest, self.active, text)

    def _suggest(self, chat: str, text: str) -> str:
        return "\n".join(command_completion.suggest(self.store, chat, text))

    def _poll_native(self) -> None:
        if not self.mailbox or len(self.jobs) >= 2 or any(n for _, _, n in self.jobs):
            return
        try:
            request = self.mailbox.read()
            if request:
                ident, text = request
                if self.native_chat is None:
                    self.native_chat = self.store.new_chat("In-game chat")
                self._submit(self.native_chat, text, ident)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(f"Native mailbox unavailable: {exc}")

    def _settings(self) -> None:  # noqa: PLR0915 - explicit settings sections
        window = tk.Toplevel(self.root)
        window.title("Joker 2 settings")
        window.geometry("560x880")
        _style_window_chrome(window, self.colors)
        form = ttk.Frame(window, padding=10)
        form.pack(fill="both", expand=True)
        settings = self.store.settings()

        def add_combo(
            parent: tk.Misc,
            label: str,
            value: str,
            values: tuple[str, ...],
            *,
            state: str = "readonly",
        ) -> tk.StringVar:
            var = tk.StringVar(value=value)
            ttk.Label(parent, text=label).pack(anchor="w")
            ttk.Combobox(parent, textvariable=var, values=values, state=state).pack(
                fill="x", pady=3
            )
            return var

        def add_check(
            parent: tk.Misc,
            text: str,
            value: bool,
            *,
            pady: int | tuple[int, int] = 0,
        ) -> tk.BooleanVar:
            var = tk.BooleanVar(value=value)
            ttk.Checkbutton(parent, text=text, variable=var).pack(anchor="w", pady=pady)
            return var

        backend = add_combo(form, "Conversation provider", "openrouter", ("openrouter",))
        router = add_combo(
            form,
            "Command interface: catalogue-driven slash commands",
            "catalogue",
            ("catalogue",),
        )
        local_interpreter = add_combo(
            form,
            "Local language model (cloud handles escalation)",
            settings.local_interpreter,
            ("none", "lfm"),
        )
        modules = ttk.LabelFrame(form, text="Aircraft modules · automatic")
        modules.pack(fill="x", pady=6)
        for info in (
            detected_module(settings.dcs_dir),
            "Available adapters: " + ", ".join(module.name for module in MODULES),
            "The current aircraft selects its catalogue. Unsupported controls stay unavailable.",
        ):
            ttk.Label(modules, text=info, wraplength=490).pack(anchor="w")
        cockpit_commands = add_check(
            modules,
            "Enable cockpit commands (single-player)",
            settings.commands_enabled and settings.gear_enabled,
            pady=5,
        )
        confirm_mode = add_combo(
            modules,
            "Destructive action execution",
            CONFIRM_MODE_LABELS[settings.confirm_destructive],
            tuple(CONFIRM_MODE_LABELS.values()),
        )
        debug = ttk.LabelFrame(form, text="Debug · execution checks")
        debug.pack(fill="x", pady=6)
        debug_execution = add_check(
            debug,
            "Show routing and execution-check details in replies",
            settings.debug_execution,
        )
        ttk.Label(
            debug,
            text="Session, aircraft, freshness, pause, permissions and control validation always stay on.",
            wraplength=490,
        ).pack(anchor="w")
        voice_frame = ttk.LabelFrame(form, text="Voice · offline CPU")
        voice_frame.pack(fill="x", pady=6)
        voice_mode = add_combo(
            voice_frame,
            "Voice mode",
            VOICE_MODE_LABELS[settings.voice_mode],
            tuple(VOICE_MODE_LABELS.values()),
        )
        voice_auto_send = add_check(
            voice_frame,
            "Auto-send voice transcript (uncheck to dictate into input box)",
            settings.voice_auto_send,
        )
        voice_tts_enabled = add_check(
            voice_frame,
            "Speak concise replies via offline TTS (skips [Debug] lines)",
            settings.voice_tts_enabled,
        )
        voice_tts_voice = add_combo(
            voice_frame,
            "Joker voice preset (Kokoro neural CPU / SAPI)",
            settings.voice_tts_voice,
            TTS_VOICES,
        )
        voice_tts_radio_filter = add_check(
            voice_frame,
            "Apply VHF cockpit radio filter to Joker voice",
            settings.voice_tts_radio_filter,
        )
        voice_ptt_key = add_combo(
            voice_frame,
            "Global PTT key / HOTAS button (works in DCS)",
            settings.voice_ptt_key,
            (*PTT_KEYS, *JOY_PTT_PRESETS),
            state="normal",
        )
        voice_model = add_combo(
            voice_frame,
            "Offline STT model (CPU int8)",
            settings.voice_model,
            VOICE_MODELS,
        )
        assists_frame = ttk.LabelFrame(form, text="Co-pilot assists & optional simulators")
        assists_frame.pack(fill="x", pady=4)
        auto_countermeasures = add_check(
            assists_frame,
            "Auto countermeasures (chaff/flare on RWR & missile launch, single-player)",
            settings.auto_countermeasures,
        )
        auto_engine_management = add_check(
            assists_frame,
            "Flight Engineer assist (warbird cooling, high-AoA & bingo callouts; DCS/BMS)",
            settings.auto_engine_management,
        )
        detected_sims = sim_registry.detect_installed_sims(
            self.mailbox.folder.parent.parent if self.mailbox else None
        )
        sim_bms = add_check(
            assists_frame,
            f"Enable Falcon BMS 4.38 plugin ({'installed' if detected_sims['bms'] else 'not found'})",
            "bms" in settings.enabled_sims,
        )
        sim_nuclear = add_check(
            assists_frame,
            f"Enable Nuclear Option plugin ({'installed' if detected_sims['nuclear_option'] else 'not found'})",
            "nuclear_option" in settings.enabled_sims,
        )
        fields: list[ttk.Entry] = []
        for label, value in (
            ("OpenRouter model", settings.cloud_model),
            ("API key (saved locally; OPENROUTER_API_KEY overrides)", self.api_key),
            (
                "DCS Saved Games profile (optional)",
                str(self.mailbox.folder.parent.parent) if self.mailbox else "",
            ),
        ):
            ttk.Label(form, text=label).pack(anchor="w")
            entry = ttk.Entry(form, show="*" if "API key" in label else "")
            entry.insert(0, value)
            entry.pack(fill="x", pady=(0, 5))
            fields.append(entry)

        key_state = credentials.status(self.store.path.parent)
        usage_line = trace_store.usage_summary(self.store)["summary"]
        ttk.Label(
            form,
            text=f"OpenRouter key source: {key_state['source']} · {usage_line}",
            wraplength=490,
        ).pack(anchor="w", pady=(0, 4))

        def clear_saved_key() -> None:
            credentials.clear(self.store.path.parent)
            fields[1].delete(0, "end")
            self.api_key = credentials.load(self.store.path.parent)
            self.status.set(self._ready_status())

        def save() -> None:
            if any(native for _, _, native in self.jobs):
                messagebox.showinfo(
                    "Pending request", "Wait for the in-game reply first.", parent=window
                )
                return
            try:
                raw_ptt = str(voice_ptt_key.get()).strip()
                if raw_ptt not in PTT_KEYS and parse_joy_ptt(raw_ptt) is None:
                    raise ValueError(
                        f"Unsupported PTT binding '{raw_ptt}'. Use a preset key or Joy0..15:Btn1..32."
                    )
                prev = self.store.settings()
                enabled_sims: list[str] = ["dcs"]
                if sim_bms.get():
                    enabled_sims.append("bms")
                if sim_nuclear.get():
                    enabled_sims.append("nuclear_option")
                updated = ChatSettings.model_validate(
                    {
                        "router": router.get(),
                        "local_interpreter": local_interpreter.get(),
                        "backend": backend.get(),
                        "cloud_model": fields[0].get(),
                        "dcs_dir": fields[2].get().strip(),
                        "cockpit_commands": cockpit_commands.get(),
                        "debug_execution": debug_execution.get(),
                        "voice_auto_send": voice_auto_send.get(),
                        "voice_ptt_key": raw_ptt,
                        "voice_model": voice_model.get(),
                        "voice_tts_enabled": voice_tts_enabled.get(),
                        "voice_tts_voice": voice_tts_voice.get(),
                        "voice_tts_radio_filter": voice_tts_radio_filter.get(),
                        "auto_countermeasures": auto_countermeasures.get(),
                        "auto_engine_management": auto_engine_management.get(),
                        "confirm_destructive": {v: k for k, v in CONFIRM_MODE_LABELS.items()}.get(
                            confirm_mode.get(), True
                        ),
                        "enabled_sims": tuple(enabled_sims),
                        "voice_mode": {v: k for k, v in VOICE_MODE_LABELS.items()}.get(
                            voice_mode.get(), voice_mode.get()
                        ),
                    }
                )
                self.store.save_settings(updated)
                credentials.save(self.store.path.parent, fields[1].get())
            except (ValueError, OSError, sqlite3.Error) as exc:
                messagebox.showerror("Cannot save settings", str(exc), parent=window)
                return
            self.api_key = credentials.load(self.store.path.parent)
            if not updated.dcs_dir:
                self.mailbox = None
            else:
                mailbox = NativeMailbox(Path(updated.dcs_dir))
                # Keep the consumed request ID when changing only backend/model/key.
                if not self.mailbox or self.mailbox.folder.resolve() != mailbox.folder.resolve():
                    self.mailbox = mailbox
            if (
                updated.voice_tts_voice != prev.voice_tts_voice
                or updated.voice_tts_radio_filter != prev.voice_tts_radio_filter
            ):
                self.speech.backend = create_speech_backend(
                    updated.voice_tts_voice,
                    radio_effect=updated.voice_tts_radio_filter,
                )
            self.speech.set_muted(not updated.voice_tts_enabled)
            self._sync_toggle_labels(updated)
            self.status.set(self._ready_status())
            self._sync_wake()
            window.destroy()

        actions = ttk.Frame(form)
        actions.pack(fill="x", pady=6)
        ttk.Button(actions, text="Clear saved key", command=clear_saved_key).pack(side="left")
        ttk.Button(actions, text="Save", command=save).pack(side="right")

    def _close(self) -> None:
        self.stop.set()
        with contextlib.suppress(Exception):
            self.voice.close()
        self._drop_wake()
        self.speech.set_muted(True)
        self.api_key = ""
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.tts_pool.shutdown(wait=False, cancel_futures=True)
        self.assist_pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def launch(store: ChatStore, dcs_dir: Path | None = None) -> None:
    ChatWindow(store, dcs_dir).root.mainloop()
