# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent low-latency Windows SAPI female synthesizer & non-blocking audio playback helpers.

Keeps a single warm hidden PowerShell System.Speech synthesizer alive so programmatic female
speech (Microsoft Zira / OneCore female) begins in <50 ms with <20 ms hard barge-in cancel.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import importlib
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

from dcsctl.core.tts import apply_radio_filter_pcm, synthesize_mic_click_pcm

_PERSISTENT_SAPI_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voiceGender = [System.Speech.Synthesis.VoiceGender]::Female
function Select-JokerVoice([bool]$female) {
  try {
    if ($female) {
      $zira = $synth.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Name -match 'Zira|Hazel|Eva|Aria|Jenny' } | Select-Object -First 1
      if ($zira) { $synth.SelectVoice($zira.VoiceInfo.Name); return }
      $synth.SelectVoiceByHints($voiceGender)
    }
  } catch {}
}
Select-JokerVoice $true
$synth.Rate = 1
[Console]::Out.WriteLine('READY')
[Console]::Out.Flush()
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  $parts = $line.Split('|', 3)
  $cmd = $parts[0]
  if ($cmd -eq 'QUIT') { break }
  elseif ($cmd -eq 'CANCEL') {
    try { $synth.SpeakAsyncCancelAll() } catch {}
  }
  elseif ($cmd -eq 'VOICE' -and $parts.Length -ge 2) {
    Select-JokerVoice ($parts[1] -eq 'female')
  }
  elseif ($cmd -eq 'RATE' -and $parts.Length -ge 2) {
    try { $synth.Rate = [Math]::Max(-10, [Math]::Min(10, [int]$parts[1])) } catch {}
  }
  elseif ($cmd -eq 'WAV' -and $parts.Length -ge 3) {
    try {
      $wavPath = $parts[1]
      $txt = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($parts[2]))
      $synth.SetOutputToWaveFile($wavPath)
      $synth.Speak($txt)
      $synth.SetOutputToDefaultAudioDevice()
      [Console]::Out.WriteLine('OK')
    } catch {
      try { $synth.SetOutputToDefaultAudioDevice() } catch {}
      [Console]::Out.WriteLine('ERR')
    }
    [Console]::Out.Flush()
  }
  elseif ($cmd -eq 'SPEAK' -and $parts.Length -ge 2) {
    try {
      $txt = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($parts[1]))
      $synth.SetOutputToDefaultAudioDevice()
      $synth.SpeakAsyncCancelAll()
      $null = $synth.SpeakAsync($txt)
      [Console]::Out.WriteLine('STARTED')
    } catch {
      [Console]::Out.WriteLine('ERR')
    }
    [Console]::Out.Flush()
  }
}
try { $synth.Dispose() } catch {}
"""


def speed_to_sapi_rate(speed: float) -> int:
    """Map speech speed multiplier (0.75..1.4) onto SAPI integer rate (-3..+4)."""
    return max(-3, min(4, round((float(speed) - 1.0) * 10.0) + 1))


def resolve_output_device(device_name: str) -> int | str | None:
    """Resolve an optional output audio device substring to a sounddevice index, or None."""
    needle = device_name.strip().lower()
    if not needle:
        return None
    try:
        sd = importlib.import_module("sounddevice")
        devices = sd.query_devices()
    except Exception:
        return None
    for idx, info in enumerate(devices):
        if (
            isinstance(info, dict)
            and int(info.get("max_output_channels", 0)) > 0
            and needle in str(info.get("name", "")).lower()
        ):
            return idx
    return None


def list_output_devices() -> tuple[str, ...]:
    """Return available audio output device names for Settings (empty if sounddevice absent)."""
    try:
        sd = importlib.import_module("sounddevice")
        devices = sd.query_devices()
    except Exception:
        return ()
    names: list[str] = []
    for info in devices:
        if isinstance(info, dict) and int(info.get("max_output_channels", 0)) > 0:
            name = str(info.get("name", "")).strip()
            if name and name not in names:
                names.append(name)
    return tuple(names)


def play_pcm16_interruptible(
    pcm: bytes,
    sample_rate: int,
    cancel: threading.Event,
    *,
    device: int | str | None = None,
) -> bool:
    """Play 16-bit mono PCM via sounddevice with <25 ms barge-in interrupt polling."""
    if not pcm or sample_rate <= 0 or cancel.is_set():
        return False
    try:
        np = importlib.import_module("numpy")
        sd = importlib.import_module("sounddevice")
    except Exception:
        return False
    even_len = len(pcm) - (len(pcm) % 2)
    sample_count = even_len // 2
    if sample_count == 0:
        return False
    arr = np.frombuffer(pcm[:even_len], dtype="<i2")
    duration_s = float(sample_count) / float(sample_rate)
    try:
        kwargs: dict[str, Any] = {
            "samplerate": int(sample_rate),
            "blocking": False,
            "latency": "low",
        }
        if device is not None:
            kwargs["device"] = device
        sd.play(arr, **kwargs)
    except Exception:
        return False
    deadline = time.monotonic() + duration_s + 0.05
    while time.monotonic() < deadline:
        if cancel.wait(0.02):
            with contextlib.suppress(Exception):
                sd.stop()
            return False
    return True


def stop_audio() -> None:
    """Immediately halt any active sounddevice playback for instant barge-in silence."""
    with contextlib.suppress(Exception):
        sd = importlib.import_module("sounddevice")
        sd.stop()


def play_mic_click(kind: str = "in", *, device_name: str = "") -> None:
    """Play a crisp 25 ms non-blocking cockpit intercom click on wake/PTT."""
    with contextlib.suppress(Exception):
        np = importlib.import_module("numpy")
        sd = importlib.import_module("sounddevice")
        pcm = synthesize_mic_click_pcm(22050, kind=kind)
        arr = np.frombuffer(pcm, dtype="<i2")
        kwargs: dict[str, Any] = {"samplerate": 22050, "blocking": False}
        dev = resolve_output_device(device_name)
        if dev is not None:
            kwargs["device"] = dev
        sd.play(arr, **kwargs)


class PersistentSapiWorker:
    """Persistent warm Windows SAPI synthesizer with <50 ms synthesis and <20 ms cancel."""

    def __init__(self, *, female: bool = True, speed: float = 1.0) -> None:
        self.female = female
        self.speed = speed
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._speaking_direct = False

    def _ensure_started(self) -> subprocess.Popen[str] | None:
        platform: str = sys.platform
        if platform != "win32":
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            proc = subprocess.Popen(  # noqa: S603 - fixed system PowerShell TTS worker
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PERSISTENT_SAPI_PS],  # noqa: S607
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                creationflags=flags,
            )
            if proc.stdout is None or proc.stdin is None:
                proc.terminate()
                return None
            self._proc = proc
            ready = proc.stdout.readline().strip()
            if ready != "READY":
                self._proc = None
                proc.terminate()
                return None
            proc.stdin.write(f"VOICE|{'female' if self.female else 'default'}\n")
            proc.stdin.write(f"RATE|{speed_to_sapi_rate(self.speed)}\n")
            proc.stdin.flush()
            return proc
        except OSError:
            return None

    def synthesize_wav(self, text: str, wav_path: Path) -> bool:
        """Synthesize text to wav_path using the warm SAPI engine (~30-60 ms)."""
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        with self._lock:
            proc = self._ensure_started()
            if proc is None or proc.stdin is None or proc.stdout is None:
                return False
            try:
                proc.stdin.write(f"WAV|{wav_path}|{b64}\n")
                proc.stdin.flush()
                return proc.stdout.readline().strip() == "OK" and wav_path.is_file()
            except OSError:
                self.close()
                return False

    def speak_direct_async(self, text: str, cancel: threading.Event) -> bool:
        """Fallback direct SAPI playback with barge-in cancel if sounddevice is unavailable."""
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        with self._lock:
            proc = self._ensure_started()
            if proc is None or proc.stdin is None or proc.stdout is None:
                return False
            try:
                proc.stdin.write(f"SPEAK|{b64}\n")
                proc.stdin.flush()
                if proc.stdout.readline().strip() != "STARTED":
                    return False
                self._speaking_direct = True
            except OSError:
                self.close()
                return False
        est_s = max(0.5, min(14.0, len(text) / (15.0 * max(0.75, self.speed))))
        try:
            if cancel.wait(est_s):
                self.cancel()
                return False
            return True
        finally:
            with self._lock:
                self._speaking_direct = False

    def cancel(self) -> None:
        """Immediately halt active direct SAPI speech without blocking the caller on readline()."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            proc = self._proc
            self._speaking_direct = False
            if proc is not None and proc.poll() is None and proc.stdin is not None:
                with contextlib.suppress(OSError):
                    proc.stdin.write("CANCEL\n")
                    proc.stdin.flush()
        finally:
            self._lock.release()

    def close(self) -> None:
        acquired = self._lock.acquire(blocking=False)
        try:
            proc = self._proc
            self._proc = None
            self._speaking_direct = False
        finally:
            if acquired:
                self._lock.release()
        if proc is not None:
            if acquired:
                with contextlib.suppress(OSError):
                    if proc.poll() is None and proc.stdin is not None:
                        proc.stdin.write("QUIT\n")
                        proc.stdin.flush()
            for stream in (proc.stdin, proc.stdout):
                close_fn = getattr(stream, "close", None)
                if callable(close_fn):
                    with contextlib.suppress(OSError, ValueError):
                        close_fn()
            with contextlib.suppress(OSError):
                proc.terminate()
                wait_fn = getattr(proc, "wait", None)
                if callable(wait_fn):
                    wait_fn(timeout=0.5)


def speak_with_persistent_sapi(  # noqa: PLR0913 - explicit DSP playback knobs
    worker: PersistentSapiWorker,
    text: str,
    cancel: threading.Event,
    *,
    radio_effect: bool = True,
    profile: str = "intercom",
    gain: float = 1.2,
    device_name: str = "",
) -> bool:
    """Synthesize via warm SAPI female worker, apply intercom DSP, and play interruptibly."""
    if cancel.is_set() or not text.strip():
        return False
    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "sapi.wav"
        if not worker.synthesize_wav(text, wav_path) or cancel.is_set():
            return False
        try:
            with wave.open(str(wav_path), "rb") as wf:
                params = wf.getparams()
                raw = wf.readframes(wf.getnframes())
        except (OSError, wave.Error):
            return False
        pcm = (
            apply_radio_filter_pcm(raw, params.framerate, profile=profile, gain=gain)
            if (radio_effect and params.sampwidth == 2 and params.nchannels == 1)
            else raw
        )
        dev = resolve_output_device(device_name)
        if play_pcm16_interruptible(pcm, params.framerate, cancel, device=dev):
            return True
    return False if cancel.is_set() else worker.speak_direct_async(text, cancel)


_WORKERS_LOCK = threading.Lock()
_WORKERS: list[PersistentSapiWorker] = []


def register_worker(worker: PersistentSapiWorker) -> PersistentSapiWorker:
    with _WORKERS_LOCK:
        _WORKERS.append(worker)
    return worker


def close_backend_worker(backend: Any) -> None:
    """Close any PersistentSapiWorker owned by a TTS backend or its fallback (no process leak)."""
    for obj in (backend, getattr(backend, "_fallback", None)):
        worker = getattr(obj, "_worker", None)
        if isinstance(worker, PersistentSapiWorker):
            worker.close()
            with _WORKERS_LOCK:
                if worker in _WORKERS:
                    _WORKERS.remove(worker)


def _cleanup_workers() -> None:
    with _WORKERS_LOCK:
        workers = list(_WORKERS)
        _WORKERS.clear()
    for w in workers:
        w.close()


atexit.register(_cleanup_workers)
