# SPDX-License-Identifier: GPL-3.0-or-later
"""Small Tk desktop companion. Network/model work stays off the Tk event loop."""

from __future__ import annotations

import atexit
import contextlib
import re
import sqlite3
import threading
import time
import tkinter as tk
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Literal

from dcsctl import reply_presentation_flow
from dcsctl.adapters import (
    cockpit_geometry,
    command_completion,
    credentials,
    dcs_runtime,
    hud_overlay,
    sapi_worker,
    sim_registry,
    trace_store,
    world_state,
)
from dcsctl.adapters.app_icon import apply_dark_titlebar, prepare_taskbar, set_window_icon
from dcsctl.adapters.chat_backend import NativeMailbox, detected_module, respond
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.assists import auto_radar
from dcsctl.assists.auto_cms import AutoCmsController
from dcsctl.assists.flight_engineer import FlightEngineerController
from dcsctl.assists.winchester import check_winchester_weapon_switch
from dcsctl.adapters.head_aim_cursor import (
    CameraUdpListener,
    HeadAimConfig,
    HeadAimCursorController,
    make_win32_platform,
)
from dcsctl.adapters.helmet_overlay import HelmetOverlay
from dcsctl.adapters.hud_overlay import HudOverlay
from dcsctl.adapters.srs_telemetry import SrsTelemetryListener
from dcsctl.adapters.tts import TTS_VOICES, SpeechQueue, create_speech_backend
from dcsctl.adapters.ui_tokens import FONT, THEMES
from dcsctl.adapters.voice import (
    AlwaysOpenRingCapture,
    ContinuousCapture,
    PttEdgeTracker,
    VoiceController,
    WakeListener,
    create_transcriber,
)
from dcsctl.adapters.world_state import WorldSnapshot
from dcsctl.core.aircraft_modules import MODULES
from dcsctl.core.assists import AssistDecision
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.flight_engineer import EngineAssistDecision
from dcsctl.core.gaze import is_inside_cockpit, world_to_cockpit_local
from dcsctl.core.helmet_ui import (
    HaloTransitionState,
    HelmetUiInputs,
    compute_halo_visual,
    step_halo_transition,
)
from dcsctl.core.hud_banner import HudTone, infer_hud_tone
from dcsctl.core.tts import SpeechPriority
from dcsctl.core.voice import (
    FOLLOW_UP_SECONDS,
    JOY_PTT_PRESETS,
    MIN_RECORD_BYTES,
    PTT_KEYS,
    SILENCE_RMS_THRESHOLD,
    STT_BACKENDS,
    VOICE_MODELS,
    VoiceModel,
    build_live_hotwords,
    clean_transcript,
    compute_rms_pcm16,
    parse_joy_ptt,
)

WAKE_READY_STATUS = "Always listening: say 'Joker' then your command."
TTS_ECHO_COOLDOWN_S = 0.25
BARGE_PEEK_INTERVAL_S = 0.15
BARGE_PEEK_TAIL_BYTES = int(16_000 * 2 * 1.6)
_BARGE_WAKE_RE = re.compile(
    r"(?:^|[\s,.!?;:-])(?:(?:hey|ok|okay)[\s,]+)?joker(?![\w'\u2019])[\s,.:;!?-]*",
    re.IGNORECASE,
)
_BARGE_INTERRUPT_RE = re.compile(
    r"\b(?:shut\s+up|stop|quiet|cancel|hold\s+on)\b",
    re.IGNORECASE,
)
HELMET_POLL_INTERVAL_S = 1.0 / 30.0
_MONOTONIC = time.monotonic
WORLD_POLL_INTERVAL_S = 0.5
AUTO_CMS_POLL_INTERVAL_S = 0.20
HUD_STATUS_HEARTBEAT_S = 2.0
POLL_INTERVAL_MS = 150
TTS_PROFILES: tuple[str, ...] = ("intercom", "clean", "vhf")
TTS_SPEEDS: tuple[str, ...] = ("0.85", "1.0", "1.1", "1.2", "1.3")
TTS_GAINS: tuple[str, ...] = ("0.8", "1.0", "1.2", "1.5", "1.8")
HUD_TTL_CHOICES: tuple[str, ...] = ("8", "12", "18", "30", "60", "120")
RING_WINDOW_CHOICES: tuple[str, ...] = ("6", "10", "12", "15", "20", "30")
BARGE_IN_PHRASES = frozenset({"stop", "/stop", "cancel", "shut up", "hold on"})
VOICE_MODE_LABELS = {
    "ptt": "Push-to-talk (hold the key below)",
    "wake": "Wake word 'Joker' (always listening)",
}
CONFIRM_MODE_LABELS = {
    True: "Repeat-call guard (eject x3; fox 2/3, pickle, jettison x2)",
    False: "Single-call eager (execute destructive & weapon release on 1 call)",
}


class _JobStopEvent(threading.Event):
    """Per-job cancel event that also observes app-wide shutdown."""

    def __init__(self, app_stop: threading.Event) -> None:
        super().__init__()
        self._app_stop = app_stop

    def is_set(self) -> bool:
        return super().is_set() or self._app_stop.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        if self.is_set():
            return True
        if timeout is None:
            while not self.is_set():
                super().wait(0.05)
            return True
        deadline = time.monotonic() + max(0.0, timeout)
        while not self.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                return False
            super().wait(min(0.05, remaining))
        return True


def _extract_explicit_queue_cmd(text: str) -> str | None:
    """Return inner command only when pilot explicitly prefixed with 'queue' / 'queued'."""
    stripped = text.strip()
    low = stripped.lower()
    for prefix in ("queued ", "queued,", "queued:", "queue ", "queue,", "queue:"):
        if low.startswith(prefix):
            rest = stripped[len(prefix) :].lstrip(" ,:.-")
            return rest or None
    return None


def _extract_barge_wake(text: str) -> str | None:
    """Extract command text after the last 'Joker' wake word (handles leading TTS echo)."""
    last_match: re.Match[str] | None = None
    for match in _BARGE_WAKE_RE.finditer(text):
        last_match = match
    if last_match is None:
        return None
    return text[last_match.end() :].strip()


def _is_barge_interrupt(heard: str, last_spoken: str = "") -> bool:
    """Return True when heard audio contains 'Joker' or an echo-safe stop/shut-up command."""
    if not heard:
        return False
    if _extract_barge_wake(heard) is not None:
        return True
    match = _BARGE_INTERRUPT_RE.search(heard)
    if match is None:
        return False
    word = " ".join(match.group(0).lower().split())
    return word == "shut up" or word not in last_spoken.lower()


def _reply_hud_title(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith(("Step ", "Checklist complete:", "Confirmed ")):
        return "JOKER · COACH"
    if stripped.startswith(
        (
            "Executed ",
            "Sent ",
            "Selected ",
            "Set ",
            "Toggled ",
            "Highlighted ",
            "Boxed ",
            "Auto countermeasures ",
            "Flight Engineer assist ",
            "Spawned ",
        )
    ):
        return "JOKER · CMD"
    if stripped.startswith(
        ("WARNING", "ALERT", "MISSILE", "BREAK ", "Unavailable:", "Command not confirmed:")
    ):
        return "JOKER · ALERT"
    return "JOKER"


def _style_window_chrome(window: tk.Tk | tk.Toplevel, colors: dict[str, str]) -> None:
    window.configure(background=colors["strata-bg"])
    apply_dark_titlebar(
        window,
        colors["strata-bg"],
        colors["strata-layer-01"],
        colors["strata-text-primary"],
    )


def _validate_hotas_binding(label: str, raw: str, *, allow_blank: bool = False) -> str:
    val = raw.strip()
    if not val and allow_blank:
        return ""
    if val not in PTT_KEYS and parse_joy_ptt(val) is None:
        hint = (
            "Leave blank or use a preset key / Joy0..15:Btn1..32."
            if allow_blank
            else "Use a preset key or Joy0..15:Btn1..32."
        )
        raise ValueError(f"Unsupported {label} binding '{val}'. {hint}")
    return val


def _make_scrollable_settings(window: tk.Toplevel, bg: str) -> tuple[ttk.Frame, ttk.Frame]:
    footer = ttk.Frame(window, padding=(10, 6))
    footer.pack(side="bottom", fill="x")
    container = ttk.Frame(window)
    container.pack(side="top", fill="both", expand=True)
    canvas = tk.Canvas(container, background=bg, highlightthickness=0, borderwidth=0)
    scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
    form = ttk.Frame(canvas, padding=10)
    win_id = canvas.create_window((0, 0), window=form, anchor="nw")
    canvas.configure(yscrollcommand=scrollbar.set)
    form.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
    window.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))
    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")
    return form, footer


def _backend_from_settings(settings: ChatSettings) -> SpeechQueue:
    return SpeechQueue(
        backend=create_speech_backend(
            settings.voice_tts_voice,
            radio_effect=settings.voice_tts_radio_filter,
            speed=settings.voice_tts_speed,
            profile=settings.voice_tts_profile,
            gain=settings.voice_tts_gain,
            device_name=settings.voice_tts_output_device,
        )
    )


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
        if dcs_dir is not None:
            store.save_settings(store.settings().model_copy(update={"dcs_dir": str(dcs_dir)}))
        prepare_taskbar()
        self.root = tk.Tk()
        self.icon = set_window_icon(self.root)
        self.root.title("Joker 2")
        self.root.geometry("760x540")
        self.root.minsize(540, 350)
        self.api_key = credentials.load(store.path.parent)
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.tts_pool = ThreadPoolExecutor(max_workers=1)
        self.assist_pool = ThreadPoolExecutor(max_workers=3)
        self.stop = threading.Event()
        self.jobs: list[tuple[Future[str], str, str | None]] = []
        self._job_mailboxes: dict[Future[str], NativeMailbox | None] = {}
        self._job_cancels: dict[Future[str], _JobStopEvent] = {}
        self._cancelled_jobs: set[Future[str]] = set()
        self._queued_voice: deque[tuple[str, str]] = deque()
        self.progress_message = ""
        self.completion_job: Future[str] | None = None
        self.completion_request = ""
        self.native_completion_request = ""
        self.completion_source = ""
        self.suggestions: tuple[str, ...] = ()
        init_settings = store.settings()
        self._voice_rms = 0.0
        self._voice_rms_at = 0.0
        self.voice = voice or VoiceController(
            capture=AlwaysOpenRingCapture(on_rms=self._on_voice_rms),
            transcriber=create_transcriber(init_settings.voice_stt_backend),
        )
        self._lock_btn_tracker = PttEdgeTracker(self.voice.ptt.poller)
        self._unlock_btn_tracker = PttEdgeTracker(self.voice.ptt.poller)
        self._smart_lock_job: Future[tuple[str, str]] | None = None
        self.helmet_overlay = HelmetOverlay(enabled=init_settings.helmet_halo_enabled)
        self.camera_udp = CameraUdpListener()
        self.head_aim = HeadAimCursorController(
            make_win32_platform(clock=_MONOTONIC),
            config=HeadAimConfig(enabled_on_start=init_settings.helmet_head_aim_enabled),
        )
        self.srs_listener = SrsTelemetryListener()
        self._helmet_lock = threading.Lock()
        self._helmet_aircraft = ""
        self._helmet_seat = "pilot"
        self._helmet_seat_eyes: dict[str, tuple[float, float, float]] = {}
        self._helmet_geom: cockpit_geometry.CockpitGeometryMap | None = None
        self._halo_transition = HaloTransitionState()
        self._halo_last_ts: float | None = None
        self._helmet_thread = threading.Thread(
            target=self._run_helmet_loop, name="joker-helmet-loop", daemon=True
        )
        self.speech = speech or _backend_from_settings(init_settings)
        self.speech.set_muted(not init_settings.voice_tts_enabled)
        if init_settings.voice_tts_enabled:
            self.tts_pool.submit(self.speech.warm)
        warm_stt = getattr(self.voice.transcriber, "warm", None)
        if callable(warm_stt) and voice is None:
            self.pool.submit(warm_stt, init_settings.voice_model)
        self.auto_cms = auto_cms or AutoCmsController()
        self.cms_job: Future[AssistDecision | None] | None = None
        self._cms_alerts: deque[AssistDecision] = deque(maxlen=8)
        self._winchester_alerts: deque[str] = deque(maxlen=4)
        self._cms_thread = threading.Thread(
            target=self._run_auto_cms_loop, name="joker-auto-cms", daemon=True
        )
        self.flight_engineer = flight_engineer or FlightEngineerController()
        self.eng_job: Future[EngineAssistDecision | None] | None = None
        self.world_job: Future[tuple[WorldSnapshot | None, str]] | None = None
        self._next_world_sample_at = 0.0
        self.voice_job: Future[str] | None = None
        self.wake = wake or WakeListener(
            capture=ContinuousCapture(on_rms=self._on_voice_rms),
            transcriber=self.voice.transcriber,
        )
        self.wake_job: Future[tuple[str, str | None]] | None = None
        self._barge_job: Future[str] | None = None
        self._barge_job_started_at = 0.0
        self._last_barge_peek_at = 0.0
        self._last_submit_at = 0.0
        self._barge_cut_pending = False
        self._barge_cut_at = 0.0
        self._tts_mute_until = 0.0
        self._last_spoken_text = ""
        self.wake_pending: deque[tuple[bytes, float, bool]] = deque(maxlen=2)
        self.wake_paused = False
        self.follow_up_since = 0.0
        self.follow_up_until = 0.0
        self.tts_job: Future[str] | None = None
        self._tts_was_speaking = False
        self._tts_echo_until = 0.0
        self._last_status_wire = ""
        self._last_status_write_at = 0.0
        self._last_status_state: tuple[HudTone, str] = ("ok", "READY")
        self._last_sim_id = ""
        self._last_sim_session = ""
        self.voice_label = tk.StringVar(value="Mic")
        self.tts_label = tk.StringVar()
        self.confirm_label = tk.StringVar()
        self.teaching_label = tk.StringVar()
        self._sync_toggle_labels(init_settings)
        profile = dcs_dir or (Path(store.settings().dcs_dir) if store.settings().dcs_dir else None)
        self.mailbox = NativeMailbox(profile) if profile else None
        self.hud_overlay = HudOverlay(self.root, enabled=init_settings.hud_overlay_enabled)
        self._hud_seq = 0
        self.native_chat: str | None = None
        self.chat_ids: list[str] = []
        self.active = ""
        self.colors = THEMES["dark"]
        self._layout()
        self._apply_theme("dark")
        self._refresh()
        if self.chat_ids and not self.store.messages(self.chat_ids[0]):
            self.active = self.chat_ids[0]
        else:
            self.active = self.store.new_chat()
        self._refresh()
        self._render()
        self._sync_wake()
        self._publish_status("ok", "READY")
        atexit.register(self._cleanup_hud_files)
        self._cms_thread.start()
        self._helmet_thread.start()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Escape>", lambda _event: self.root.iconify())
        self.root.after(POLL_INTERVAL_MS, self._poll)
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
        ttk.Button(
            sidebar, textvariable=self.teaching_label, command=self._toggle_teaching_mode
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
        with contextlib.suppress(AttributeError, tk.TclError):
            vbar = ttk.Scrollbar(
                self.transcript.frame, orient="vertical", command=self.transcript.yview
            )
            vbar.pack(side="right", fill="y", before=self.transcript.vbar)
            self.transcript.configure(yscrollcommand=vbar.set)
            self.transcript.vbar.destroy()
            self.transcript.vbar = vbar
        init_s = self.store.settings()
        self.aircraft_status = tk.StringVar(
            value=detected_module(init_s.dcs_dir, init_s.enabled_sims)
        )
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
        ttk.Button(bottom, text="Stop", command=self._stop_speaking).pack(side="right", padx=(6, 0))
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
        style.map(
            "Vertical.TScrollbar",
            background=[
                ("active", colors["strata-text-secondary"]),
                ("pressed", colors["strata-info"]),
            ],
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
            self.transcript.frame.configure(background=colors["strata-bg"])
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
            deleted = self.active
            self.store.delete(deleted)
            self._queued_voice = deque(
                (cid, cmd) for cid, cmd in self._queued_voice if cid != deleted
            )
            if self.native_chat == deleted:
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

    def _clear_barge_buffer(self) -> None:
        wake = getattr(self, "wake", None)
        clear_fn = getattr(getattr(wake, "capture", None), "clear_recent", None)
        if callable(clear_fn):
            clear_fn()
        barge_job = getattr(self, "_barge_job", None)
        if barge_job is not None:
            barge_job.cancel()
        self._barge_job = None
        self._barge_job_started_at = 0.0

    def _submit(self, chat: str, text: str, native_id: str | None = None) -> None:
        self._barge_in(cancel_jobs=False)
        self._last_submit_at = time.monotonic()
        self._clear_barge_buffer()
        self.store.append(chat, "user", text)
        self.progress_message = ""
        job_stop = _JobStopEvent(self.stop)
        future = self.pool.submit(
            respond,
            self.store,
            chat,
            text,
            job_stop,
            self.api_key,
            on_progress=self._set_progress,
        )
        self.jobs.append((future, chat, native_id))
        self._job_mailboxes[future] = self.mailbox
        cancels = getattr(self, "_job_cancels", None)
        if cancels is not None:
            cancels[future] = job_stop
        self.status.set("Pending · processing local command or chat…")
        self._publish_status("thinking", "THINKING")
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

    def _hud_folders(self, *, all_sims: bool = False) -> tuple[Path, ...]:
        folders: list[Path] = []
        snap = None if all_sims else world_state.get_world_engine().latest()
        active_sim = snap.sim if (snap is not None and snap.session) else ""
        if self.mailbox is not None and active_sim in ("", "dcs"):
            folders.append(self.mailbox.folder)
        if "nuclear_option" in self.store.settings().enabled_sims and active_sim in (
            "",
            "nuclear_option",
        ):
            folders.append(hud_overlay.nuclear_option_hud_dir())
        return tuple(folders)

    def _active_sim_tag(self) -> str:
        snap = world_state.get_world_engine().latest()
        base = ""
        if snap is not None and snap.aircraft:
            if snap.assessment.phase != "offline":
                base = f" · {snap.aircraft} [{snap.assessment.phase.upper()}]"
            else:
                base = f" · {snap.aircraft}"
        coach = world_state.get_coach_controller().active()
        if coach is not None and not coach.completed and coach.steps:
            step_num = min(coach.current_index + 1, len(coach.steps))
            base += f" · CHECKLIST {step_num}/{len(coach.steps)}"
        elif self.store.settings().teaching_mode:
            base += " · TEACHING"
        return base

    def _native_hud_active(self) -> bool:
        snap = world_state.get_world_engine().latest()
        if snap is None or not snap.session:
            return False
        if snap.sim == "nuclear_option":
            return True
        if snap.sim == "dcs":
            dcs_dir = self.store.settings().dcs_dir.strip()
            return (
                bool(dcs_dir)
                and (Path(dcs_dir) / "Scripts" / "Hooks" / "dcsctl-chat-hook.lua").is_file()
            )
        return False

    def _sync_overlay_visibility(self) -> None:
        want = self.store.settings().hud_overlay_enabled and not self._native_hud_active()
        self.hud_overlay.set_enabled(want)

    def _cleanup_hud_files(self) -> None:
        with contextlib.suppress(Exception):
            hud_overlay.clear_hud_files(self._hud_folders(all_sims=True), self._next_hud_id())

    def _publish_status(self, tone: HudTone, state_label: str) -> None:
        self._last_status_state = (tone, state_label)
        pill_text = f"● JOKER {state_label}{self._active_sim_tag()}"
        visual_wire = hud_overlay.format_status_wire(tone, pill_text)
        now = time.monotonic()
        stale = (now - self._last_status_write_at) >= HUD_STATUS_HEARTBEAT_S
        if visual_wire == self._last_status_wire and not stale:
            return
        if visual_wire != self._last_status_wire:
            self._sync_overlay_visibility()
            self.hud_overlay.set_status(tone, pill_text)
        folders = self._hud_folders()
        wire = hud_overlay.format_status_wire(tone, pill_text, timestamp_s=int(time.time()))
        if not folders or hud_overlay.write_hud_files(folders, status_wire=wire):
            self._last_status_wire = visual_wire
            self._last_status_write_at = now

    def _publish_hud(self, tone: HudTone, title: str, body: str, ttl: int | None = None) -> None:
        dwell = self.store.settings().hud_banner_ttl_s if ttl is None else ttl
        self._sync_overlay_visibility()
        self.hud_overlay.show_banner(tone, title, body, dwell)
        folders = self._hud_folders()
        if not folders:
            return
        wire = hud_overlay.build_hud_banner_wire(self._next_hud_id(), dwell, tone, title, body)
        hud_overlay.write_hud_files(folders, banner_wire=wire)

    def _cancel_active_jobs(self) -> int:
        cancels = getattr(self, "_job_cancels", None)
        cancelled = getattr(self, "_cancelled_jobs", None)
        count = 0
        for future, _, _ in self.jobs:
            if cancelled is not None and future in cancelled:
                continue
            if cancels is not None and future in cancels:
                cancels[future].set()
            if cancelled is not None:
                cancelled.add(future)
            count += 1
        queued = getattr(self, "_queued_voice", None)
        if queued is not None:
            queued.clear()
        self.progress_message = ""
        return count

    def _barge_in(self, *, cancel_jobs: bool = True) -> None:
        speech = getattr(self, "speech", None)
        if speech is not None:
            speech.interrupt(clear_queue=True)
        sapi_worker.stop_audio()
        self._tts_was_speaking = False
        self._tts_echo_until = 0.0
        self._last_spoken_text = ""
        if cancel_jobs:
            self._cancel_active_jobs()

    def _stop_speaking(self) -> None:
        self._barge_in(cancel_jobs=True)
        self.status.set("Speech stopped.")
        self._publish_status("ok", "READY")

    def _voice_start(self) -> None:
        if self.voice_job is not None or self.voice.state != "idle":
            return
        self._barge_in()
        if self.wake.running:  # Free the microphone; some devices allow one input stream.
            self._drop_wake()
            self.wake_paused = True
        try:
            self.voice.start_listening()
        except Exception as exc:  # UI boundary: PortAudio errors are not OSError subclasses.
            self.status.set(str(exc))
            return
        settings = self.store.settings()
        if settings.voice_tts_mic_click:
            sapi_worker.play_mic_click("in", device_name=settings.voice_tts_output_device)
        self.voice_label.set("Listening…")
        world_state.get_world_engine().pin_gaze_snapshot(ttl_s=8.0)
        self.status.set("Listening… release PTT to transcribe.")
        self._publish_status("listening", "LISTENING")
        self._publish_hud("listening", "JOKER · MIC LIVE", "Listening... release PTT.", ttl=30)

    def _voice_stop(self) -> None:
        if self.voice.state != "listening":
            return
        try:
            pcm16 = self.voice.stop_listening()
        except (DcsctlError, OSError, RuntimeError) as exc:
            self.voice_label.set("Mic")
            self.status.set(str(exc))
            self._publish_status("warn", "MIC ERROR")
            return
        if not pcm16:
            self.voice_label.set("Mic")
            self.status.set("No speech detected.")
            self._publish_status("ok", "READY")
            self._publish_hud("warn", "JOKER · MIC", "No speech detected.", ttl=3)
            return
        model = self.store.settings().voice_model
        self.voice_label.set("Transcribing…")
        self.status.set("Transcribing voice…")
        self._publish_status("thinking", "TRANSCRIBING")
        self._publish_hud("thinking", "JOKER · TRANSCRIBING", "Transcribing voice...", ttl=15)
        self.voice_job = self.pool.submit(self.voice.transcribe, pcm16, model)

    def _sync_toggle_labels(self, settings: ChatSettings) -> None:
        self.tts_label.set("TTS: On" if settings.voice_tts_enabled else "TTS: Off")
        self.confirm_label.set("Guard: Repeat" if settings.confirm_destructive else "Guard: Eager")
        self.teaching_label.set("Mode: Teaching" if settings.teaching_mode else "Mode: Action")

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

    def _toggle_teaching_mode(self) -> None:
        teaching = not self.store.settings().teaching_mode
        updated = self.store.settings().model_copy(update={"teaching_mode": teaching})
        self.store.save_settings(updated)
        self._sync_toggle_labels(updated)
        self.status.set(
            "Mode: Teaching (box 1 switch at a time and wait for you)."
            if teaching
            else "Mode: Action (execute procedures and commands immediately)."
        )

    def _deliver_transcript(self, text: str) -> None:
        if not text:
            self.status.set("No speech detected.")
            self._publish_status("ok", "READY")
            return
        low = text.strip().lower().rstrip(".!?")
        if low in BARGE_IN_PHRASES:
            self._stop_speaking()
            return
        if low in ("quiet", "/quiet"):
            self._set_tts_enabled(False, "TTS muted (say 'resume' to unmute).")
            self._publish_status("warn", "MUTED")
            return
        if low in ("resume", "/resume"):
            self._set_tts_enabled(True, "TTS resumed.")
            self._publish_status("ok", "READY")
            return
        settings = self.store.settings()
        queued_cmd = _extract_explicit_queue_cmd(text)
        cancelled = getattr(self, "_cancelled_jobs", ())
        active_jobs = [j for j in self.jobs if j[0] not in cancelled]
        busy = any(chat == self.active for _, chat, _ in active_jobs) or len(active_jobs) >= 2
        if settings.voice_auto_send:
            if queued_cmd is not None and busy:
                dropped = ""
                if len(self._queued_voice) >= 2:
                    _, dropped = self._queued_voice.popleft()
                self._queued_voice.append((self.active, queued_cmd))
                if dropped:
                    msg = f"Voice queue full — dropped '{dropped}', queued: {queued_cmd}"
                    self.status.set(msg)
                    self._publish_hud("warn", "JOKER · QUEUED", msg, ttl=settings.hud_banner_ttl_s)
                else:
                    self.status.set(
                        f"Queued voice command ({len(self._queued_voice)}): {queued_cmd}"
                    )
                    self._publish_hud(
                        "thinking", "JOKER · QUEUED", queued_cmd, ttl=settings.hud_banner_ttl_s
                    )
                self._publish_status("thinking", "THINKING")
                return
            cmd = queued_cmd if queued_cmd is not None else text
            if busy:
                self._barge_in(cancel_jobs=True)
            try:
                self._publish_hud("thinking", "YOU", cmd, ttl=settings.hud_banner_ttl_s)
                self._submit(self.active, cmd)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.status.set(str(exc))
            return
        existing = self.entry.get().strip()
        combined = f"{existing} {text}".strip() if existing else text
        self.entry.delete(0, "end")
        self.entry.insert(0, combined)
        self.entry.focus_set()
        self.status.set("Voice transcribed to input box; press Enter to send.")
        self._publish_status("ok", "READY")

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
        self._poll_smart_lock_buttons()
        action = self.voice.poll_ptt(self.store.settings().voice_ptt_key)
        if action == "start":
            self._voice_start()
        elif action == "stop":
            self._voice_stop()
        if self.wake_paused and self.voice.state == "idle" and self.voice_job is None:
            self.wake_paused = False
            with contextlib.suppress(Exception):
                self.voice.close()
            self._sync_wake(announce=False)
        if not self.stop.is_set():
            self.root.after(80, self._poll_voice)

    def _can_run_smart_lock(self, settings: ChatSettings) -> bool:
        if (
            not settings.commands_enabled
            or "dcs" not in settings.enabled_sims
            or not settings.dcs_dir.strip()
        ):
            return False
        snap = world_state.get_world_engine().latest()
        if snap is not None:
            return (
                snap.sim == "dcs"
                and bool(snap.session)
                and snap.assessment.phase != "offline"
                and not snap.context.paused
                and not snap.context.multiplayer
            )
        st = dcs_runtime.fresh_bridge_status(Path(settings.dcs_dir), 5.0)
        if not st or not st.get("aircraft") or not st.get("session"):
            return False
        if st.get("paused", "").lower() in ("true", "1"):
            return False
        return st.get("multiplayer", "").lower() not in ("true", "1")

    def _run_smart_lock(
        self, settings: ChatSettings, action: Literal["acquire", "drop"]
    ) -> tuple[str, str]:
        world_state.get_world_engine().clear_pinned_gaze()
        try:
            if action == "acquire":
                text = auto_radar.execute_radar_targeting(
                    settings, action="acquire", intent="gaze", stop=self.stop
                )
            else:
                text = auto_radar.execute_radar_targeting(settings, action="drop", stop=self.stop)
        except InterruptedError:
            return action, ""
        except Exception as exc:  # UI boundary: HOTAS button press must never break Tk loop.
            return action, f"Radar command failed: {exc}"
        return action, text

    def _poll_smart_lock_buttons(self) -> None:
        settings = self.store.settings()
        job: Future[tuple[str, str]] | None = getattr(self, "_smart_lock_job", None)
        if job is not None and job.done():
            self._smart_lock_job = None
            reply = ""
            with contextlib.suppress(Exception):
                _, reply = job.result()
            if reply:
                tone: HudTone = (
                    "ok"
                    if reply.startswith(("Shoot cue!", "Locked ", "Lock dropped", "Tracking "))
                    else "warn"
                )
                self._publish_hud(
                    tone, "JOKER · RADAR", reply, ttl=min(settings.hud_banner_ttl_s, 12)
                )
                self.status.set(reply)
                if settings.voice_tts_enabled:
                    self._speak(reply)
        lock_tracker: PttEdgeTracker | None = getattr(self, "_lock_btn_tracker", None)
        unlock_tracker: PttEdgeTracker | None = getattr(self, "_unlock_btn_tracker", None)
        if lock_tracker is None or unlock_tracker is None:
            return
        lock_bind = settings.smart_lock_button.strip()
        unlock_bind = settings.smart_unlock_button.strip()
        lock_edge = lock_tracker.poll(lock_bind) if lock_bind else None
        unlock_edge = unlock_tracker.poll(unlock_bind) if unlock_bind else None
        if getattr(self, "_smart_lock_job", None) is not None or self.stop.is_set():
            return
        action: Literal["acquire", "drop"] | None = (
            "acquire" if lock_edge == "start" else ("drop" if unlock_edge == "start" else None)
        )
        if action is None or not self._can_run_smart_lock(settings):
            return
        self._barge_in(cancel_jobs=False)
        hud_msg = (
            "Acquiring gazed bandit + best missile..."
            if action == "acquire"
            else "Dropping radar lock..."
        )
        self._publish_hud("thinking", "JOKER · RADAR", hud_msg, ttl=5)
        self.status.set(hud_msg)
        self._smart_lock_job = self.assist_pool.submit(self._run_smart_lock, settings, action)

    def _drop_wake(self) -> None:
        try:
            with contextlib.suppress(Exception):
                self.wake.stop()
        finally:
            self.wake_pending.clear()
            if self.wake_job is not None:
                self.wake_job.cancel()
            self.wake_job = None
            barge_job = getattr(self, "_barge_job", None)
            if barge_job is not None:
                barge_job.cancel()
            self._barge_job = None
            self._barge_cut_pending = False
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

    def _peek_barge_text(self, pcm16: bytes, model: VoiceModel) -> str:
        tr = self.wake.transcriber
        fast_fn = getattr(type(tr), "transcribe_fast", None)
        raw = fast_fn(tr, pcm16, model) if callable(fast_fn) else tr.transcribe(pcm16, model)
        return clean_transcript(str(raw))

    def _transcribe_barge_phrase(
        self,
        pcm16: bytes,
        model: VoiceModel,
        follow_up: bool,
    ) -> tuple[str, str | None]:
        heard, command = self.wake.transcribe(pcm16, model, follow_up)
        if command is None and heard:
            command = _extract_barge_wake(heard)
        return heard, command

    def _barge_peek_audio(self, *, speaking: bool = True) -> bytes:
        seg = getattr(self.wake, "segmenter", None)
        buf = getattr(seg, "buffer", b"") if seg is not None else b""
        if len(buf) >= MIN_RECORD_BYTES:
            return bytes(buf[-BARGE_PEEK_TAIL_BYTES:])
        if not speaking:
            return b""
        recent_fn = getattr(getattr(self.wake, "capture", None), "recent_pcm", None)
        if callable(recent_fn):
            recent = recent_fn()
            if (
                isinstance(recent, (bytes, bytearray))
                and len(recent) >= MIN_RECORD_BYTES
                and compute_rms_pcm16(bytes(recent)) >= SILENCE_RMS_THRESHOLD
            ):
                return bytes(recent[-BARGE_PEEK_TAIL_BYTES:])
        return b""

    def _poll_barge_peek(self, now: float, speaking: bool) -> None:
        barge_job = getattr(self, "_barge_job", None)
        if barge_job is not None and barge_job.done():
            started_at = getattr(self, "_barge_job_started_at", 0.0)
            self._barge_job = None
            self._barge_job_started_at = 0.0
            heard = ""
            with contextlib.suppress(Exception):
                heard = barge_job.result()
            stale_peek = (not speaking) and started_at < getattr(self, "_last_submit_at", 0.0)
            if (not stale_peek) and _is_barge_interrupt(
                heard, getattr(self, "_last_spoken_text", "")
            ):
                self._barge_in(cancel_jobs=True)
                self._clear_barge_buffer()
                self._barge_cut_pending = True
                self._barge_cut_at = now
                self._tts_mute_until = now + FOLLOW_UP_SECONDS
                settings = self.store.settings()
                if settings.voice_tts_mic_click:
                    sapi_worker.play_mic_click("in", device_name=settings.voice_tts_output_device)
                self.follow_up_since = now
                self.follow_up_until = now + FOLLOW_UP_SECONDS
                self.status.set("Joker interrupted — listening.")
                self._publish_status("listening", "LISTENING")
                return
        cancelled = getattr(self, "_cancelled_jobs", ())
        has_jobs = any(j[0] not in cancelled for j in getattr(self, "jobs", ()))
        if (not speaking and not has_jobs) or getattr(self, "_barge_job", None) is not None:
            return
        if (not speaking) and (now - getattr(self, "_last_submit_at", 0.0)) < 0.45:
            return
        if (now - getattr(self, "_last_barge_peek_at", 0.0)) < BARGE_PEEK_INTERVAL_S:
            return
        tail = self._barge_peek_audio(speaking=speaking)
        if not tail:
            return
        self._last_barge_peek_at = now
        self._barge_job_started_at = now
        self._barge_job = self.pool.submit(
            self._peek_barge_text, tail, self.store.settings().voice_model
        )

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
            self._tts_mute_until = 0.0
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
        self._poll_barge_peek(now, speaking)
        in_tts = speaking or now < self._tts_echo_until
        for utt in utterances:
            self.wake_pending.append((utt, now, not in_tts))
        if self.wake_job is not None or not self.wake_pending:
            return
        pcm, captured_at, allow_follow_up = self.wake_pending.popleft()
        follow_up = allow_follow_up and (self.follow_up_since <= captured_at < self.follow_up_until)
        allow_mid_wake = (not allow_follow_up) or getattr(self, "_barge_cut_pending", False)
        self._barge_cut_pending = False
        wake_fn = self._transcribe_barge_phrase if allow_mid_wake else self.wake.transcribe
        self.wake_job = self.pool.submit(
            wake_fn,
            pcm,
            self.store.settings().voice_model,
            follow_up,
        )

    def _wake_result(self, heard: str, command: str | None) -> None:
        now = time.monotonic()
        if command is None:
            if heard and _is_barge_interrupt(heard, getattr(self, "_last_spoken_text", "")):
                self._stop_speaking()
                self.follow_up_since = now
                self.follow_up_until = now + FOLLOW_UP_SECONDS
                self._tts_mute_until = now + FOLLOW_UP_SECONDS
                self._publish_status("listening", "LISTENING")
                return
            if heard:
                self.status.set(f"Heard (no wake word): {heard}")
            return
        if command:
            mid = _extract_barge_wake(command)
            if mid is not None:
                command = mid
        explicit_queue = bool(command) and _extract_explicit_queue_cmd(command) is not None
        recent_cut = (now - getattr(self, "_barge_cut_at", 0.0)) < 2.5
        self._barge_in(cancel_jobs=not explicit_queue)
        self._clear_barge_buffer()
        settings = self.store.settings()
        if settings.voice_tts_mic_click and not recent_cut:
            sapi_worker.play_mic_click("in", device_name=settings.voice_tts_output_device)
        if not command:
            self.follow_up_since = now
            self.follow_up_until = now + FOLLOW_UP_SECONDS
            self._tts_mute_until = now + FOLLOW_UP_SECONDS
            self.status.set("Joker is listening: say your command.")
            self._publish_status("listening", "LISTENING")
            return
        self.follow_up_since = 0.0
        self.follow_up_until = 0.0
        self._tts_mute_until = 0.0
        self._deliver_transcript(command)

    def _speak(self, text: str, *, priority: SpeechPriority = "routine") -> None:
        if getattr(self.speech, "muted", False):
            return
        if getattr(getattr(self, "voice", None), "state", "idle") == "listening":
            return
        if time.monotonic() < getattr(self, "_tts_mute_until", 0.0):
            return
        self.speech.interrupt(clear_queue=True)
        self._clear_barge_buffer()
        if self.speech.enqueue(text, priority=priority) > 0:
            self._last_spoken_text = text.lower()
            self._tts_was_speaking = True
            self._publish_status("ok", "SPEAKING")
            self.tts_job = self.tts_pool.submit(self.speech.speak_next)

    def _poll_world(self, settings: ChatSettings) -> None:
        if self.world_job is not None:
            if not self.world_job.done():
                return
            job = self.world_job
            self.world_job = None
            with contextlib.suppress(Exception):
                snap, label = job.result()
                self.aircraft_status.set(label)
                if snap is not None and snap.session:
                    prev_sim = getattr(self, "_last_sim_id", "")
                    sim_changed = bool(prev_sim and snap.sim != prev_sim)
                    session_changed = bool(
                        self._last_sim_session and snap.session != self._last_sim_session
                    )
                    if sim_changed or session_changed:
                        self.hud_overlay.clear_banner()
                        hud_overlay.clear_hud_files(
                            self._hud_folders(all_sims=True), self._next_hud_id()
                        )
                        self._last_status_wire = ""
                        if not self.jobs and self.store.messages(self.active):
                            self.active = self.store.new_chat()
                            self.native_chat = None
                            self._refresh()
                            self._render()
                    self._last_sim_id = snap.sim
                    self._last_sim_session = snap.session
                coach_note = world_state.get_coach_controller().pop_notification()
                if coach_note:
                    self._publish_hud(
                        "ok",
                        "JOKER · COACH",
                        coach_note,
                        ttl=max(settings.hud_banner_ttl_s, 15),
                    )
                    if settings.voice_tts_enabled:
                        self._speak(coach_note)
                self._refresh_voice_hotwords(snap)
                self._sync_overlay_visibility()
        now = time.monotonic()
        if now < self._next_world_sample_at or self.stop.is_set():
            return
        self._next_world_sample_at = now + WORLD_POLL_INTERVAL_S

        def _sample(cur: ChatSettings) -> tuple[WorldSnapshot | None, str]:
            opt = sim_registry.active_optional_sim(cur.enabled_sims)
            snap = world_state.get_world_engine().sample_active(
                cur, optional_live=opt, allow_tactical_refresh=True, sync_tactical=False
            )
            if snap is not None:
                prof = Path(cur.dcs_dir) if cur.dcs_dir.strip() else None
                allow_hl = bool(
                    cur.commands_enabled
                    and not snap.context.multiplayer
                    and snap.sim == "dcs"
                    and prof is not None
                )
                world_state.get_coach_controller().poll_progress(
                    prof, snap.context, allow_highlight=allow_hl
                )
            label = detected_module(cur.dcs_dir, cur.enabled_sims)
            return snap, label

        self.world_job = self.assist_pool.submit(_sample, settings)

    def _publish_job_hud(
        self,
        settings: ChatSettings,
        text: str,
        native_id: str | None,
        wrote_native_hud: bool,
    ) -> bool:
        dwell = settings.hud_banner_ttl_s
        hud_title = _reply_hud_title(text)
        pres = reply_presentation_flow(native_id or self._next_hud_id(), dwell, hud_title, text)
        if native_id or not wrote_native_hud:
            folders = self._hud_folders()
            if folders:
                hud_overlay.write_hud_files(folders, banner_wire=pres.hud_wire)
            self._sync_overlay_visibility()
            self.hud_overlay.show_banner(infer_hud_tone(text), hud_title, text, dwell)
            return bool(native_id) or wrote_native_hud
        hud_overlay.append_hud_history(self._hud_folders(), pres.hud_wire)
        self.hud_overlay.show_banner(infer_hud_tone(text), hud_title, text, dwell)
        return wrote_native_hud

    def _poll(self) -> None:
        settings = self.store.settings()
        self.hud_overlay.tick()
        wrote_native_hud = False
        for job in self.jobs[:]:
            future, chat, native_id = job
            if not future.done():
                if self.progress_message:
                    self.status.set(f"Pending · {self.progress_message}")
                continue
            self.progress_message = ""
            cancels = getattr(self, "_job_cancels", None)
            if cancels is not None:
                cancels.pop(future, None)
            cancelled = getattr(self, "_cancelled_jobs", None)
            if cancelled is not None and future in cancelled:
                cancelled.discard(future)
                self._job_mailboxes.pop(future, None)
                self.jobs.remove(job)
                continue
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
                if same_mailbox:
                    wrote_native_hud = self._publish_job_hud(
                        settings, text, native_id, wrote_native_hud
                    )
                if settings.voice_tts_enabled:
                    pres = reply_presentation_flow(
                        native_id or self._next_hud_id(),
                        settings.hud_banner_ttl_s,
                        _reply_hud_title(text),
                        text,
                    )
                    self._speak(pres.spoken_text)
                self.status.set("Reply received." if not text.startswith("Unavailable:") else text)
            except Exception as exc:  # UI boundary: storage failures must not kill polling.
                self.status.set(f"Could not save reply: {exc}")
            self.jobs.remove(job)
            self._render()
        self._drain_queued_voice_and_status(settings)
        self._poll_world(settings)
        self._poll_native()
        self._poll_auto_cms()
        self._poll_flight_engineer()
        self._poll_completion()
        last_hb = getattr(self, "_last_status_write_at", None)
        if last_hb is not None and (time.monotonic() - last_hb) >= HUD_STATUS_HEARTBEAT_S:
            tone, label = self._last_status_state
            self._publish_status(tone, label)
        if not self.stop.is_set():
            self.root.after(POLL_INTERVAL_MS, self._poll)

    def _drain_queued_voice_and_status(self, settings: ChatSettings) -> None:
        cancelled = getattr(self, "_cancelled_jobs", ())
        active_jobs = [j for j in self.jobs if j[0] not in cancelled]
        while not active_jobs and self._queued_voice:
            target_chat, next_cmd = self._queued_voice.popleft()
            if target_chat not in self.chat_ids:
                self.status.set(f"Dropped queued voice command for deleted chat: {next_cmd}")
                continue
            with contextlib.suppress(ValueError, OSError, sqlite3.Error):
                self._publish_hud("thinking", "YOU", next_cmd, ttl=settings.hud_banner_ttl_s)
                self._submit(target_chat, next_cmd)
            break
        if not active_jobs and self.voice.state == "idle" and self.voice_job is None:
            speaking = self.tts_job is not None and not self.tts_job.done()
            if not speaking and not self.follow_up_until:
                self._publish_status(
                    "ok" if settings.voice_tts_enabled else "warn",
                    "READY" if settings.voice_tts_enabled else "MUTED",
                )

    def _on_voice_rms(self, rms: float) -> None:
        self._voice_rms = max(0.0, min(1.0, float(rms)))
        self._voice_rms_at = _MONOTONIC()

    def _refresh_voice_hotwords(self, snap: WorldSnapshot | None) -> None:
        set_hw = getattr(self.voice.transcriber, "set_hotwords", None)
        if snap is None or not callable(set_hw):
            return
        gaze_names = (snap.gazed_switch.hint,) if snap.gazed_switch is not None else ()
        stores = (snap.context.stores,) if snap.context.stores else ()
        airfields: list[str] = []
        callsigns: list[str] = []
        if snap.context.carrier_deck:
            airfields.append(snap.context.carrier_deck)
        if "Stations:" in snap.radios_summary:
            tail = snap.radios_summary.split("Stations:", 1)[1]
            for chunk in tail.split(";"):
                st_nm = chunk.strip().split("(", 1)[0].strip()
                if st_nm:
                    callsigns.append(st_nm)
        words = build_live_hotwords(
            snap.aircraft,
            airfields=tuple(airfields),
            callsigns=tuple(callsigns),
            stores=stores,
            gaze_names=gaze_names,
        )
        set_hw(words)

    def _step_helmet_runtime(self, now: float | None = None) -> None:
        ts = _MONOTONIC() if now is None else now
        settings = self.store.settings()
        snap = world_state.get_world_engine().latest()
        with self._helmet_lock:
            if settings.srs_telemetry_enabled:
                self.srs_listener.start()
                srs_snap = self.srs_listener.poll()
                if srs_snap is not None:
                    world_state.get_world_engine().set_srs_snapshot(srs_snap)
            else:
                self.srs_listener.stop()
            pose = self.camera_udp.poll_latest() or (snap.camera_pose if snap is not None else None)
            if snap is not None and snap.sim == "dcs":
                want_seat = self._helmet_seat
                if pose is not None and len(self._helmet_seat_eyes) > 1:
                    eye_local = world_to_cockpit_local(pose)[0]
                    want_seat = cockpit_geometry.detect_active_seat(
                        eye_local, self._helmet_seat_eyes
                    )
                if snap.aircraft != self._helmet_aircraft or want_seat != self._helmet_seat:
                    self._helmet_aircraft = snap.aircraft
                    self._helmet_seat = want_seat
                    self._helmet_seat_eyes = {}
                    with contextlib.suppress(DcsctlError, OSError):
                        install = Path(dcs_runtime.find_install().path)
                        saved = Path(settings.dcs_dir) if settings.dcs_dir.strip() else None
                        if snap.aircraft.upper().startswith("F-14"):
                            self._helmet_seat_eyes = {
                                "pilot": (7.1149, 1.3985, 0.0),
                                "rio": (5.5962, 1.605, 0.0),
                            }
                        self._helmet_geom = cockpit_geometry.load_cockpit_geometry(
                            install, snap.aircraft, seat=want_seat, saved_games_dir=saved
                        )
                        self.head_aim.set_geometry(self._helmet_geom)
            ha = self.head_aim.step(pose) if pose is not None else None
            geom = self._helmet_geom
        world_state.get_world_engine().set_gazed_switch(ha.passive_gaze if ha is not None else None)
        if ha is not None and geom is not None:
            in_cockpit = ha.inside_cockpit
        elif pose is not None and geom is not None:
            in_cockpit = is_inside_cockpit(pose, geom.cockpit_eye_xyz)
        elif pose is not None:
            in_cockpit = is_inside_cockpit(pose, (0.0, 0.0, 0.0), max_dist_m=10.0)
        else:
            in_cockpit = False
        self._apply_helmet_halo(settings, snap, pose, in_cockpit, ts)

    def _apply_helmet_halo(
        self,
        settings: ChatSettings,
        snap: WorldSnapshot | None,
        pose: object,
        in_cockpit: bool,
        ts: float,
    ) -> None:
        sim_fg = self.helmet_overlay.is_sim_foreground()
        voice_active = (
            self.voice.state == "listening"
            or (self.follow_up_until > 0.0 and ts < self.follow_up_until)
            or (ts - self._voice_rms_at < 0.35 and self._voice_rms >= 0.04)
        )
        caution_warn = bool(
            snap is not None
            and any(
                k in a
                for a in snap.cockpit_alerts
                for k in (
                    "CAUTION",
                    "WARN",
                    "FIRE",
                    "FUEL LOW",
                    "JAMMED",
                    "RWR SAM",
                    "RWR AI",
                    "RWR LOCK",
                    "RWR LAUNCH",
                    "RWR THREAT",
                )
            )
        )
        in_sim = bool(
            snap is not None and snap.assessment.phase != "offline" and not snap.context.paused
        )
        raw_vis = compute_halo_visual(
            HelmetUiInputs(
                sim_foreground=sim_fg,
                in_simulation=in_sim,
                in_cockpit=in_cockpit,
                menu_open=bool(getattr(pose, "menu_open", False)),
                missile_launch=bool(
                    snap is not None and (snap.threat.missile_launch or snap.threat.ir_threat)
                ),
                radar_lock=bool(snap is not None and snap.threat.radar_lock),
                hostile_in_gaze=bool(snap is not None and snap.hostile_in_gaze),
                caution_warn=caution_warn,
                voice_active=voice_active,
                voice_rms=self._voice_rms,
                now_s=ts,
                enabled=settings.helmet_halo_enabled,
            )
        )
        prev_ts: float | None = getattr(self, "_halo_last_ts", None)
        dt_s = 0.0 if prev_ts is None else max(0.0, ts - prev_ts)
        self._halo_last_ts = ts
        prev_tr: HaloTransitionState = getattr(self, "_halo_transition", HaloTransitionState())
        vis, self._halo_transition = step_halo_transition(prev_tr, raw_vis, dt_s, duration_s=0.5)
        scaled_op = max(0.0, min(1.0, vis.opacity * settings.helmet_halo_opacity))
        self.helmet_overlay.set_enabled(settings.helmet_halo_enabled)
        self.helmet_overlay.apply_visual(
            vis.model_copy(update={"opacity": scaled_op}),
            target_rect=self.helmet_overlay.last_rect,
        )
        self.helmet_overlay.pump_messages()

    def _run_helmet_loop(self) -> None:
        with contextlib.suppress(OSError):
            self.camera_udp.start()
        try:
            while not self.stop.is_set():
                with contextlib.suppress(Exception):
                    self._step_helmet_runtime()
                self.stop.wait(HELMET_POLL_INTERVAL_S)
        finally:
            with contextlib.suppress(Exception):
                self.helmet_overlay.close()

    def _run_auto_cms_loop(self) -> None:
        while not self.stop.is_set():
            with contextlib.suppress(Exception):
                settings = self.store.settings()
                if settings.commands_enabled and (
                    self.mailbox is not None or any(sim != "dcs" for sim in settings.enabled_sims)
                ):
                    decision = self.auto_cms.step(settings, self.stop)
                    if decision is not None:
                        self._cms_alerts.append(decision)
                if settings.commands_enabled and self.mailbox is not None:
                    winchester = check_winchester_weapon_switch(settings, self.stop)
                    if winchester:
                        self._winchester_alerts.append(winchester)
            self.stop.wait(AUTO_CMS_POLL_INTERVAL_S)

    def _poll_auto_cms(self) -> None:
        alerts = getattr(self, "_cms_alerts", None)
        if alerts:
            while alerts:
                self._handle_cms_decision(alerts.popleft())
        w_alerts = getattr(self, "_winchester_alerts", None)
        if w_alerts:
            while w_alerts:
                _emit_assist_alert(
                    self,
                    "JOKER · WEAPONS",
                    w_alerts.popleft(),
                    ttl=self.store.settings().hud_banner_ttl_s,
                )
        cms_thread = getattr(self, "_cms_thread", None)
        if cms_thread is not None and cms_thread.is_alive():
            return
        _poll_assist_job(
            self,
            "cms_job",
            self._handle_cms_decision,
            lambda s: (
                s.commands_enabled
                and (self.mailbox is not None or any(sim != "dcs" for sim in s.enabled_sims))
            ),
            self.auto_cms.step,
        )

    def _handle_cms_decision(self, decision: AssistDecision) -> None:
        dwell = self.store.settings().hud_banner_ttl_s
        if decision.callout:
            _emit_assist_alert(self, "JOKER · CMS", decision.callout, ttl=dwell)
        if decision.bingo_alert:
            _emit_assist_alert(
                self,
                "JOKER · BINGO CMS",
                decision.bingo_alert,
                ttl=dwell,
                update_status=not decision.callout,
            )

    def _poll_flight_engineer(self) -> None:
        def _on_eng(decision: EngineAssistDecision) -> None:
            if decision.callout:
                _emit_assist_alert(
                    self,
                    "JOKER · ENG",
                    decision.callout,
                    ttl=self.store.settings().hud_banner_ttl_s,
                )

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
        window.geometry("580x760")
        window.minsize(480, 480)
        _style_window_chrome(window, self.colors)
        form, actions = _make_scrollable_settings(window, self.colors["strata-bg"])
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
            settings.router,
            ("catalogue", "relay"),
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
            detected_module(settings.dcs_dir, settings.enabled_sims),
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
        voice_stt_backend = add_combo(
            voice_frame,
            "Offline STT backend (Sherpa CPU / Faster-Whisper)",
            settings.voice_stt_backend,
            STT_BACKENDS,
        )
        row1 = ttk.Frame(voice_frame)
        row1.pack(fill="x")
        col1a, col1b = ttk.Frame(row1), ttk.Frame(row1)
        col1a.pack(side="left", fill="x", expand=True, padx=(0, 4))
        col1b.pack(side="left", fill="x", expand=True, padx=(4, 0))
        voice_tts_profile = add_combo(
            col1a, "TTS DSP profile", settings.voice_tts_profile, TTS_PROFILES
        )
        voice_tts_speed = add_combo(col1b, "TTS speed", str(settings.voice_tts_speed), TTS_SPEEDS)
        row2 = ttk.Frame(voice_frame)
        row2.pack(fill="x")
        col2a, col2b = ttk.Frame(row2), ttk.Frame(row2)
        col2a.pack(side="left", fill="x", expand=True, padx=(0, 4))
        col2b.pack(side="left", fill="x", expand=True, padx=(4, 0))
        voice_tts_gain = add_combo(col2a, "TTS gain", str(settings.voice_tts_gain), TTS_GAINS)
        voice_tts_output_device = add_combo(
            col2b,
            "TTS output device (blank=default)",
            settings.voice_tts_output_device,
            ("", *sapi_worker.list_output_devices()),
            state="normal",
        )
        row3 = ttk.Frame(voice_frame)
        row3.pack(fill="x")
        col3a, col3b = ttk.Frame(row3), ttk.Frame(row3)
        col3a.pack(side="left", fill="x", expand=True, padx=(0, 4))
        col3b.pack(side="left", fill="x", expand=True, padx=(4, 0))
        hud_banner_ttl = add_combo(
            col3a, "HUD dwell (sec)", str(settings.hud_banner_ttl_s), HUD_TTL_CHOICES
        )
        world_ring_window = add_combo(
            col3b,
            "Telemetry memory (sec)",
            str(round(settings.world_ring_window_s)),
            RING_WINDOW_CHOICES,
        )
        voice_tts_mic_click = add_check(
            voice_frame,
            "Play intercom mic-click chirp on wake/PTT",
            settings.voice_tts_mic_click,
        )
        hud_overlay_enabled = add_check(
            voice_frame,
            "Always-on-top HUD status pill & banner overlay (DCS / BMS / Nuclear Option)",
            settings.hud_overlay_enabled,
        )
        helmet_halo_enabled = add_check(
            voice_frame,
            "Helmet optical gaze halo ring (in-game 3D cockpit only)",
            settings.helmet_halo_enabled,
        )
        ttk.Label(voice_frame, text="Helmet halo opacity scale (0.0 - 1.5)").pack(anchor="w")
        helmet_halo_opacity = ttk.Scale(
            voice_frame,
            from_=0.0,
            to=1.5,
            orient="horizontal",
        )
        helmet_halo_opacity.set(settings.helmet_halo_opacity)
        helmet_halo_opacity.pack(fill="x", pady=(0, 4))
        helmet_head_aim_enabled = add_check(
            voice_frame,
            "Helmet 2D TrackIR magnetic cursor snapping (experimental)",
            settings.helmet_head_aim_enabled,
        )
        srs_telemetry_enabled = add_check(
            voice_frame,
            "Read-only SRS radio/IFF telemetry (UDP 7082)",
            settings.srs_telemetry_enabled,
        )
        assists_frame = ttk.LabelFrame(form, text="Co-pilot assists & optional simulators")
        assists_frame.pack(fill="x", pady=4)
        row_t6 = ttk.Frame(assists_frame)
        row_t6.pack(fill="x")
        col_t6a, col_t6b = ttk.Frame(row_t6), ttk.Frame(row_t6)
        col_t6a.pack(side="left", fill="x", expand=True, padx=(0, 4))
        col_t6b.pack(side="left", fill="x", expand=True, padx=(4, 0))
        hotas_choices = ("", "Joy0:Btn30", "Joy0:Btn29", *JOY_PTT_PRESETS, *PTT_KEYS)
        smart_lock_button = add_combo(
            col_t6a,
            "Smart Lock + Missile HOTAS (blank=off)",
            settings.smart_lock_button,
            hotas_choices,
            state="normal",
        )
        smart_unlock_button = add_combo(
            col_t6b,
            "Drop Radar Lock HOTAS (blank=off)",
            settings.smart_unlock_button,
            hotas_choices,
            state="normal",
        )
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
        teaching_mode = add_check(
            assists_frame,
            "Teaching mode (box 1 switch at a time and wait for you; off = execute immediately)",
            settings.teaching_mode,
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
                raw_ptt = _validate_hotas_binding("PTT", str(voice_ptt_key.get()))
                raw_lock_btn = _validate_hotas_binding(
                    "Smart Lock", str(smart_lock_button.get()), allow_blank=True
                )
                raw_unlock_btn = _validate_hotas_binding(
                    "Drop Lock", str(smart_unlock_button.get()), allow_blank=True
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
                        "smart_lock_button": raw_lock_btn,
                        "smart_unlock_button": raw_unlock_btn,
                        "voice_model": voice_model.get(),
                        "voice_stt_backend": voice_stt_backend.get(),
                        "voice_tts_enabled": voice_tts_enabled.get(),
                        "voice_tts_voice": voice_tts_voice.get(),
                        "voice_tts_radio_filter": voice_tts_radio_filter.get(),
                        "voice_tts_profile": voice_tts_profile.get(),
                        "voice_tts_speed": float(voice_tts_speed.get()),
                        "voice_tts_gain": float(voice_tts_gain.get()),
                        "voice_tts_output_device": voice_tts_output_device.get().strip(),
                        "voice_tts_mic_click": voice_tts_mic_click.get(),
                        "hud_banner_ttl_s": int(hud_banner_ttl.get()),
                        "hud_overlay_enabled": hud_overlay_enabled.get(),
                        "helmet_halo_enabled": helmet_halo_enabled.get(),
                        "helmet_halo_opacity": (
                            round(float(raw_op), 2)
                            if isinstance((raw_op := helmet_halo_opacity.get()), (int, float))
                            else prev.helmet_halo_opacity
                        ),
                        "helmet_head_aim_enabled": helmet_head_aim_enabled.get(),
                        "srs_telemetry_enabled": srs_telemetry_enabled.get(),
                        "world_ring_window_s": float(world_ring_window.get()),
                        "auto_countermeasures": auto_countermeasures.get(),
                        "auto_engine_management": auto_engine_management.get(),
                        "teaching_mode": teaching_mode.get(),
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
                or updated.voice_tts_speed != prev.voice_tts_speed
                or updated.voice_tts_profile != prev.voice_tts_profile
                or updated.voice_tts_gain != prev.voice_tts_gain
                or updated.voice_tts_output_device != prev.voice_tts_output_device
            ):
                self.speech.interrupt(clear_queue=True)
                sapi_worker.close_backend_worker(self.speech.backend)
                self.speech.backend = create_speech_backend(
                    updated.voice_tts_voice,
                    radio_effect=updated.voice_tts_radio_filter,
                    speed=updated.voice_tts_speed,
                    profile=updated.voice_tts_profile,
                    gain=updated.voice_tts_gain,
                    device_name=updated.voice_tts_output_device,
                )
                if updated.voice_tts_enabled:
                    self.tts_pool.submit(self.speech.warm)
            self._sync_overlay_visibility()
            if updated.helmet_head_aim_enabled != prev.helmet_head_aim_enabled:
                with self._helmet_lock:
                    self.head_aim.close()
                    self.head_aim = HeadAimCursorController(
                        make_win32_platform(clock=_MONOTONIC),
                        geometry=self._helmet_geom,
                        config=HeadAimConfig(enabled_on_start=updated.helmet_head_aim_enabled),
                    )
            if updated.voice_stt_backend != prev.voice_stt_backend:
                self.voice.transcriber = create_transcriber(updated.voice_stt_backend)
                self.wake.transcriber = self.voice.transcriber
                warm_stt = getattr(self.voice.transcriber, "warm", None)
                if callable(warm_stt):
                    self.pool.submit(warm_stt, updated.voice_model)
            world_state.get_world_engine().set_window_s(updated.world_ring_window_s)
            self.speech.set_muted(not updated.voice_tts_enabled)
            self._sync_toggle_labels(updated)
            self._last_status_wire = ""
            self._publish_status(
                "ok" if updated.voice_tts_enabled else "warn",
                "READY" if updated.voice_tts_enabled else "MUTED",
            )
            self.status.set(self._ready_status())
            self._sync_wake()
            window.destroy()

        ttk.Button(actions, text="Clear saved key", command=clear_saved_key).pack(side="left")
        ttk.Button(actions, text="Save", command=save).pack(side="right")

    def _close(self) -> None:
        self.stop.set()
        self._barge_in()
        hud_overlay.clear_hud_files(self._hud_folders(all_sims=True), self._next_hud_id())
        self.hud_overlay.destroy()
        helmet_thread = getattr(self, "_helmet_thread", None)
        if helmet_thread is not None and helmet_thread.is_alive():
            helmet_thread.join(timeout=1.5)
        else:
            with contextlib.suppress(Exception):
                self.helmet_overlay.close()
        with self._helmet_lock:
            with contextlib.suppress(Exception):
                self.head_aim.close()
            with contextlib.suppress(Exception):
                self.camera_udp.close()
            with contextlib.suppress(Exception):
                self.srs_listener.stop()
        with contextlib.suppress(Exception):
            self.voice.close()
        self._drop_wake()
        self.speech.set_muted(True)
        sapi_worker.close_backend_worker(self.speech.backend)
        self.api_key = ""
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.tts_pool.shutdown(wait=False, cancel_futures=True)
        self.assist_pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def launch(store: ChatStore, dcs_dir: Path | None = None) -> None:
    ChatWindow(store, dcs_dir).root.mainloop()
