# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline CPU voice capture, Sherpa-ONNX & Faster-Whisper STT, and global Windows PTT polling."""

VOICE_INSTALL_HINT = (
    "Voice extras are not installed. Run `uv sync --extra voice` to enable offline STT."
)
SHERPA_INSTALL_HINT = (
    "Sherpa-ONNX is not installed. Install `sherpa-onnx` or fall back to Faster-Whisper."
)
DEFAULT_PRE_ROLL_MS = 300
RMS_PROFILE_SLICES = 20
SHERPA_HOTWORDS_SCORE = 1.5
AVIATION_INITIAL_PROMPT = (
    "Hey Joker. Jester, brakes, speedbrake, airbrake, pop the boards, tailhook, landing gear, "
    "flaps, dogfight, select guns, break lock, unlock, drop lock, master arm, go hot, "
    "combat power, climb power, cruise power, max continuous, radiators auto, flight engineer, "
    "eject, chaff, flares, auto countermeasures, AMRAAM, Sparrow, Phoenix, HMCS, TACAN, ILS, "
    "nav mode, stores config, main power, air refuel door, AWACS, battery switch, "
    "navigation lights, landing lights."
)
