class ChatSettings(StrictModel):
    backend: Literal["relay", "openrouter"] = "openrouter"
    router: Literal["catalogue", "relay"] = "catalogue"
    local_interpreter: Literal["none", "lfm"] = "none"
    cloud_model: str = Field(default="openai/gpt-4.1-mini", max_length=200)
    dcs_dir: str = Field(default="", max_length=1000)
    cockpit_commands: bool | None = None
    debug_execution: bool = False
    allow_gear: bool = False
    allow_commands: bool = False
    voice_auto_send: bool = True
    voice_ptt_key: str = Field(default="F8", max_length=32)
    voice_model: VoiceModel = "base.en"
    voice_tts_enabled: bool = True
    voice_tts_voice: str = Field(default="af_heart", max_length=64)
    voice_tts_radio_filter: bool = True
    auto_countermeasures: bool = False
    auto_engine_management: bool = False
    confirm_destructive: bool = True
    enabled_sims: tuple[SimId, ...] = ("dcs",)
    voice_mode: VoiceMode = "ptt"
