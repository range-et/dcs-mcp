# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure offline TTS sanitization (stripping [Debug] lines) and priority speech queue."""

SpeechPriority = Literal["urgent", "routine"]
MAX_SPOKEN_CHARS = 320
MAX_SPEECH_QUEUE = 16

_UNIT_FORMS: dict[str, tuple[str, str]] = {
    "nm": ("nautical mile", "nautical miles"),
    "kt": ("knot", "knots"),
    "kts": ("knot", "knots"),
    "kias": ("knot", "knots"),
    "fpm": ("foot per minute", "feet per minute"),
    "ft": ("foot", "feet"),
    "m/s": ("meter per second", "meters per second"),
    "kg": ("kilogram", "kilograms"),
    "lb": ("pound", "pounds"),
    "lbs": ("pound", "pounds"),
    "deg": ("degree", "degrees"),
    "°": ("degree", "degrees"),
    "°c": ("degree Celsius", "degrees Celsius"),
}
_SPEECH_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?:(nm|kias|kts?|fpm|ft|m/s|kg|lbs?|deg)\b|(°c)\b|(°))",
    re.IGNORECASE,
)
