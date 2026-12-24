# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure voice push-to-talk key definitions, settings helpers, and transcript cleanup."""

VoiceModel = Literal["tiny.en", "base.en", "small.en"]
VoiceState = Literal["idle", "listening", "transcribing"]

VOICE_MODELS: tuple[VoiceModel, ...] = ("tiny.en", "base.en", "small.en")
SAMPLE_RATE_HZ = 16_000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2
MAX_RECORD_SECONDS = 30
MIN_RECORD_SECONDS = 0.25
MIN_RECORD_BYTES = int(SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES * MIN_RECORD_SECONDS)
MAX_RECORD_BYTES = SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES * MAX_RECORD_SECONDS
SILENCE_RMS_THRESHOLD = 120.0

# Standard Windows virtual-key codes for non-intrusive global push-to-talk polling.
PTT_KEYS: dict[str, int | None] = {
    "None": None,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
    "Pause": 0x13,
    "ScrollLock": 0x91,
    "CapsLock": 0x14,
    "RightCtrl": 0xA3,
    "RightAlt": 0xA5,
    "Mouse4": 0x05,
    "Mouse5": 0x06,
}

_SILENCE_TOKENS = frozenset(
    {
        "[blank_audio]",
        "(blank audio)",
        "[silence]",
        "(silence)",
        "[no speech]",
        "(no speech)",
        "...",
    }
)
