# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure voice push-to-talk key definitions, settings helpers, and transcript cleanup."""

VoiceModel = Literal["tiny.en", "base.en", "small.en"]
VoiceState = Literal["idle", "listening", "transcribing"]
VoiceMode = Literal["ptt", "wake"]
GateEvent = Literal["none", "start", "end", "drop"]

VOICE_MODELS: tuple[VoiceModel, ...] = ("tiny.en", "base.en", "small.en")
SAMPLE_RATE_HZ = 16_000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2
MAX_RECORD_SECONDS = 30
MIN_RECORD_SECONDS = 0.25
MIN_RECORD_BYTES = int(SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES * MIN_RECORD_SECONDS)
MAX_RECORD_BYTES = SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES * MAX_RECORD_SECONDS
SILENCE_RMS_THRESHOLD = 120.0

# Hands-free wake word: 30 ms frames gated against a tracked background level.
FRAME_SAMPLES = 480
CAPTURE_QUEUE_FRAMES = 400
GATE_RATIO = 4.0
GATE_MIN_RMS = 200.0
GATE_HANG_FRAMES = 20
GATE_MIN_SPEECH_FRAMES = 8
GATE_MAX_FRAMES = 333
PREROLL_FRAMES = 10
FOLLOW_UP_SECONDS = 6.0
WAKE_RE = re.compile(
    r"^\s*(?:(?:hey|ok|okay)[\s,]+)?(?:joker|jokers|jocker|choker|joke her)(?![\w'\u2019])[\s,.:;!?-]*",
    re.IGNORECASE,
)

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

# Common HOTAS / TX16S joystick button PTT presets (WinMM slot 0..15, button 1..32).
JOY_PTT_PRESETS: tuple[str, ...] = (
    "Joy0:Btn24",
    "Joy0:Btn25",
    "Joy0:Btn1",
    "Joy0:Btn2",
)

_JOY_PTT_RE = re.compile(r"^Joy([0-9]|1[0-5]):Btn([1-9]|[12][0-9]|3[0-2])$")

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

_VOICE_FIXES: tuple[tuple[str, str], ...] = (
    (r"\bbrake\s+lock\b", "break lock"),
    (r"\blockup\b", "lock up"),
    (r"\bbandages?\b", "bandits"),
    (r"\bthe\s+mix\b", "the MiGs"),
    (r"\bvector\s+me(?:ter|et)\b", "vector me to"),
    (r"\b(?:wear|vera),?\s+(?:the\s+|are\s+the\s+)?bandits?\b", "where are the bandits"),
    (r"\bair\s+breaks?\b", "airbrake"),
    (r"\bspeed\s+breaks?\b", "speedbrake"),
    (r"\bwheel\s+breaks?\b", "wheel brakes"),
    (r"\bills(?=\s+(?:button|mode|frequency|channel|approach|on|off|switch)\b)", "ILS"),
    (r"\bfox[\s-]*(?:one|1)\b", "fox 1"),
    (r"\bfox[\s-]*(?:two|to|too|2)\b", "fox 2"),
    (r"\bfox[\s-]*(?:three|3)\b", "fox 3"),
    (r"\blantern\b", "lantirn"),
    (r"\bunsto\b", "unstow"),
    (r"\bat\s*flier\b|\batflier\b", "atflir"),
    (r"\bshk\s*val\s*on\b|\bskval\s*on\b|\bshk\s*valon\b", "shkval on"),
    (r"\bshk\s*val\b|\bskval\b", "shkval"),
    (r"\bshot\s*less\b", "shuttle"),
    (r"\bsecond\s+make\b", "second MiG"),
    (r"(?<!\bpop )(?<!\bextend )(?<!\bretract )(?<!\bdeploy )(?<!\bopen )(?<!\bclose )(?<!\bstow )\bthe\s+board\b", "the boat"),
    (r"\bwindow\s+i\s+turn\b", "when do I turn"),
    (r"\btri\s+emergency\s+gear\b", "try emergency gear"),
    (r"\b(?:tanis|stannis)\b", "Stennis"),
    (r"\bnight\s*fishing\b", "night vision"),
    (r"\byear\s+point\b", "steerpoint"),
    (r"\bauto\s+arc\b", "auto alert"),
    (r"\bfireball\b", "furball"),
    (r"\blabel(?:'s|s)\s+gone\b", "labels on"),
    (r"\bgun\s*fallen\b", "gun funnel"),
)
