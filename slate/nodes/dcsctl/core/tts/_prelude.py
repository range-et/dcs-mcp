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
    "ft/min": ("foot per minute", "feet per minute"),
    "ft/s": ("foot per second", "feet per second"),
    "deg/s": ("degree per second", "degrees per second"),
    "lb/hr": ("pound per hour", "pounds per hour"),
    "lbs/hr": ("pound per hour", "pounds per hour"),
    "m/s": ("meter per second", "meters per second"),
    "ft": ("foot", "feet"),
    "kg": ("kilogram", "kilograms"),
    "lb": ("pound", "pounds"),
    "lbs": ("pound", "pounds"),
    "deg": ("degree", "degrees"),
    "inhg": ("inch of mercury", "inches of mercury"),
    "°": ("degree", "degrees"),
    "°c": ("degree Celsius", "degrees Celsius"),
    "°f": ("degree Fahrenheit", "degrees Fahrenheit"),
    "°m": ("degree magnetic", "degrees magnetic"),
    "°t": ("degree true", "degrees true"),
}
_SPEECH_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?:(m/s|ft/s|ft/min|deg/s|lbs?/hr)\b"
    r"|(nm|kias|kts?|fpm|ft|kg|lbs?|deg|inhg)\b(?!/)"
    r"|(°[cfmt])\b"
    r"|(°)(?![A-Za-z])"
    r"|(°)(?=[A-Za-z]))",
    re.IGNORECASE,
)
