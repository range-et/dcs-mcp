# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline CPU voice capture, Sherpa-ONNX & Faster-Whisper STT, and global Windows PTT polling."""

VOICE_INSTALL_HINT = (
    "Voice extras are not installed. Run `uv sync --extra voice` to enable offline STT."
)
SHERPA_INSTALL_HINT = (
    "Sherpa-ONNX is not installed. Install `sherpa-onnx` or fall back to Faster-Whisper."
)
DEFAULT_PRE_ROLL_MS = 300
PTT_POST_RELEASE_TAIL_S = 0.06
RMS_PROFILE_SLICES = 20
SHERPA_HOTWORDS_SCORE = 1.5
WHISPER_VAD_PARAMETERS: dict[str, Any] = {
    "threshold": 0.35,
    "min_speech_duration_ms": 100,
    "min_silence_duration_ms": 400,
    "speech_pad_ms": 200,
}
AVIATION_INITIAL_PROMPT = (
    "Hey Joker. Lock that bandit, switch target, drop lock, break lock, unlock, TWS, STT, "
    "BVR, ACM, dogfight, select guns, Fox One, Fox Two, Fox Three, Sparrow, Sidewinder, "
    "AMRAAM, Phoenix, Master Arm hot, go hot, fuel state, vector to the carrier, boat, "
    "Stennis, Marshal inbound, Hornet ball, Clara, salute, request permission to land, "
    "ATC, tower, COMM 1, COMM 2, bogey dope, picture, pop the boards, speedbrake, airbrake, "
    "tailhook down, landing gear, flaps, auto countermeasures, chaff, flares, HMCS, TACAN, "
    "ILS, AWACS, Jester, combat power, climb power, cruise power, radiators auto, eject."
)
