# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent session-scoped background DCS-BIOS TCP state mirror.

Maintains a single daemon TCP reader on 127.0.0.1:7778 so static cold-and-dark
cockpit switches swept by DCS-BIOS's 10 Hz round-robin autosync remain cached
for the active DCS session, while immediately clearing memory on session change,
aircraft change, or stream disconnect so stale bytes never leak across flights.
"""

from __future__ import annotations

import atexit
import contextlib
import socket
import threading
import time
from collections.abc import Callable

from dcsctl.adapters.dcs_runtime import BIOS_TCP_PORT
from dcsctl.core.dcsbios import ACFT_NAME, ExportMemory, StreamDecoder

ConnectFn = Callable[[tuple[str, int], float], socket.socket]


def _clone_memory(memory: ExportMemory) -> ExportMemory:
    snap = ExportMemory()
    snap._data[:] = memory._data
    snap._seen[:] = memory._seen
    snap._updated[:] = memory._updated
    snap.last_frame_at = memory.last_frame_at
    return snap


class BiosMirror:
    """Thread-safe, session-scoped background mirror of the DCS-BIOS TCP stream."""

    def __init__(
        self,
        *,
        connect_fn: ConnectFn = socket.create_connection,
        retry_delay: float = 0.25,
    ) -> None:
        self._connect_fn = connect_fn
        self._retry_delay = retry_delay
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._session = ""
        self._aircraft = ""
        self._memory = ExportMemory()
        self._frames = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None

    def ensure(self, session: str, aircraft: str) -> None:
        """Start or reuse the background TCP reader, resetting state on session change."""
        with self._lock:
            if session != self._session or aircraft != self._aircraft:
                self._session = session
                self._aircraft = aircraft
                self._memory = ExportMemory()
                self._frames = 0
            if self._thread is None or not self._thread.is_alive():
                self._stop = threading.Event()
                stop_ev = self._stop
                self._thread = threading.Thread(
                    target=self._run,
                    args=(stop_ev,),
                    name="dcsctl-bios-mirror",
                    daemon=True,
                )
                self._thread.start()

    def stop(self) -> None:
        """Stop the background reader and close any open socket."""
        with self._lock:
            self._stop.set()
            sock = self._sock
            thread = self._thread
            self._sock = None
            self._thread = None
            self._memory = ExportMemory()
            self._frames = 0
            self._session = ""
            self._aircraft = ""
            self._cond.notify_all()
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def peek(self, session: str, aircraft: str) -> tuple[ExportMemory, int]:
        """Ensure background streaming and immediately return cached memory without blocking."""
        self.ensure(session, aircraft)
        with self._lock:
            return _clone_memory(self._memory), self._frames

    def observe_stream(
        self,
        session: str,
        aircraft: str,
        seconds: float,
        observe: Callable[[ExportMemory], bool],
        stop: threading.Event | None = None,
    ) -> tuple[ExportMemory, int]:
        """Evaluate ``observe`` against cloned mirror snapshots until True or timeout."""
        self.ensure(session, aircraft)
        deadline = time.monotonic() + seconds
        while True:
            if stop is not None and stop.is_set():
                with self._lock:
                    return _clone_memory(self._memory), self._frames
            with self._lock:
                snap = _clone_memory(self._memory)
                frames = self._frames
            if observe(snap):
                return snap, frames
            with self._lock:
                if self._frames != frames:
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return _clone_memory(self._memory), self._frames
                self._cond.wait(timeout=min(0.25, remaining))

    def _apply_frames(self, frames: list[bytes]) -> None:
        now = time.monotonic()
        with self._lock:
            for frame in frames:
                self._memory.apply(frame, received_at=now)
                acft = self._memory.string(ACFT_NAME)
                if acft in ("", "NONE"):
                    self._memory = ExportMemory()
                    self._frames = 0
                else:
                    self._frames += 1
            self._cond.notify_all()

    def _drain_socket(self, sock: socket.socket, stop: threading.Event) -> None:
        decoder = StreamDecoder()
        sock.settimeout(0.5)
        while not stop.is_set():
            try:
                data = sock.recv(65535)
            except TimeoutError:
                continue
            except OSError:
                return
            if not data:
                return
            frames = decoder.feed(data)
            if frames:
                self._apply_frames(frames)

    def _run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                sock = self._connect_fn(("127.0.0.1", BIOS_TCP_PORT), 1.0)
            except OSError:
                stop.wait(self._retry_delay)
                continue
            with self._lock:
                if stop.is_set():
                    aborted = True
                else:
                    aborted = False
                    self._sock = sock
            if aborted:
                with contextlib.suppress(OSError):
                    sock.close()
                return
            try:
                self._drain_socket(sock, stop)
            finally:
                with contextlib.suppress(OSError):
                    sock.close()
                with self._lock:
                    if self._sock is sock:
                        self._sock = None
                    self._memory = ExportMemory()
                    self._frames = 0
                    self._cond.notify_all()


_MIRROR_LOCK = threading.Lock()
_MIRROR: BiosMirror | None = None


def get_mirror() -> BiosMirror:
    """Return the process-wide persistent DCS-BIOS mirror."""
    global _MIRROR  # noqa: PLW0603 - single process-wide background TCP mirror
    with _MIRROR_LOCK:
        if _MIRROR is None:
            _MIRROR = BiosMirror()
        return _MIRROR


def stop_mirror() -> None:
    """Stop and clear the process-wide DCS-BIOS mirror."""
    global _MIRROR  # noqa: PLW0603 - single process-wide background TCP mirror
    with _MIRROR_LOCK:
        mirror = _MIRROR
        _MIRROR = None
    if mirror is not None:
        mirror.stop()


atexit.register(stop_mirror)
