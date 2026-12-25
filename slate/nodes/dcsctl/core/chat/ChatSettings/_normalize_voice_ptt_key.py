@field_validator("voice_ptt_key", mode="before")
@classmethod
def _normalize_voice_ptt_key(cls, value: object) -> str:
    return normalize_ptt_key(value)
