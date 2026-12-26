# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline CPU TTS adapter (Windows SAPI + optional VHF radio filter) and priority SpeechQueue."""

_SAPI_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "$s.Rate = 1; "
    "$s.Speak($env:DCSCTL_TTS_TEXT)"
)

_SAPI_WAV_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "$s.Rate = 1; "
    "$s.SetOutputToWaveFile($env:DCSCTL_TTS_WAV); "
    "$s.Speak($env:DCSCTL_TTS_TEXT); "
    "$s.Dispose()"
)

_PLAY_WAV_SCRIPT = (
    "(New-Object System.Media.SoundPlayer $env:DCSCTL_TTS_WAV).PlaySync()"
)

TTS_VOICES: tuple[str, ...] = ("af_heart", "af_bella", "af_nova", "af_sky", "sapi")
KOKORO_ASSET_PAIRS: tuple[tuple[str, str], ...] = (
    ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin"),
    ("kokoro-v1.0.onnx", "voices-v1.0.bin"),
)
