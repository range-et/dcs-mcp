# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure offline TTS sanitization (stripping [Debug] lines) and priority speech queue."""

SpeechPriority = Literal["urgent", "routine"]
MAX_SPOKEN_CHARS = 320
MAX_SPEECH_QUEUE = 16
