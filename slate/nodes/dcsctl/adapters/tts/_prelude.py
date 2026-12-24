# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline CPU TTS adapter (Windows SAPI) and thread-safe priority SpeechQueue."""

_SAPI_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "$s.Rate = 1; "
    "$s.Speak($env:DCSCTL_TTS_TEXT)"
)
