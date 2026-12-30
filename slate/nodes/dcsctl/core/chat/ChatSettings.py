class ChatSettings(StrictModel):
    backend: Literal["relay", "openrouter"] = "openrouter"
    router: Literal["catalogue", "relay"] = "catalogue"
    local_interpreter: Literal["none", "lfm"] = "none"
    cloud_model: str = Field(default="google/gemini-3.5-flash-lite", max_length=200)
    dcs_dir: str = Field(default="", max_length=1000)
    cockpit_commands: bool | None = None
    debug_execution: bool = False
    allow_gear: bool = False
    allow_commands: bool = False
    voice_auto_send: bool = True
    voice_ptt_key: str = Field(default="F8", max_length=32)
    smart_lock_button: str = Field(default="Joy0:Btn30", max_length=32)
    smart_unlock_button: str = Field(default="Joy0:Btn29", max_length=32)
    voice_model: VoiceModel = "base.en"
    voice_tts_enabled: bool = True
    voice_tts_voice: str = Field(default="sapi_female", max_length=64)
    voice_tts_radio_filter: bool = True
    voice_tts_speed: float = Field(default=1.0, ge=0.75, le=1.4)
    voice_tts_gain: float = Field(default=1.2, ge=0.5, le=2.0)
    voice_tts_profile: Literal["clean", "intercom", "vhf"] = "intercom"
    voice_tts_output_device: str = Field(default="", max_length=200)
    voice_tts_mic_click: bool = True
    hud_banner_ttl_s: int = Field(default=120, ge=5, le=120)
    hud_overlay_enabled: bool = True
    helmet_halo_enabled: bool = True
    helmet_halo_opacity: float = Field(default=1.0, ge=0.0, le=1.5)
    helmet_head_aim_enabled: bool = False
    voice_stt_backend: Literal["auto", "sherpa", "faster_whisper"] = "auto"
    srs_telemetry_enabled: bool = False
    world_ring_window_s: float = Field(default=12.0, ge=3.0, le=60.0)
    auto_countermeasures: bool = False
    auto_engine_management: bool = False
    teaching_mode: bool = False
    confirm_destructive: bool = True
    enabled_sims: tuple[SimId, ...] = ("dcs",)
    voice_mode: VoiceMode = "ptt"
