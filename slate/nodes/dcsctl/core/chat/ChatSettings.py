class ChatSettings(StrictModel):
    backend: Literal["relay", "openrouter"] = "openrouter"
    router: Literal["catalogue", "relay"] = "catalogue"
    local_interpreter: Literal["none", "lfm"] = "none"
    cloud_model: str = Field(default="openrouter/free", max_length=200)
    dcs_dir: str = Field(default="", max_length=1000)
    cockpit_commands: bool | None = None
    debug_execution: bool = False
    allow_gear: bool = False
    allow_commands: bool = False
    voice_auto_send: bool = True
    voice_ptt_key: str = Field(default="F8", max_length=32)
    voice_model: VoiceModel = "base.en"
    voice_tts_enabled: bool = False
    voice_mode: VoiceMode = "ptt"
