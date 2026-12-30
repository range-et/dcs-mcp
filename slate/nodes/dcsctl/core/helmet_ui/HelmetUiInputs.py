class HelmetUiInputs(StrictModel):
    sim_foreground: bool = False
    in_simulation: bool = False
    in_cockpit: bool = False
    menu_open: bool = False
    missile_launch: bool = False
    radar_lock: bool = False
    hostile_in_gaze: bool = False
    caution_warn: bool = False
    voice_active: bool = False
    voice_rms: float = 0.0
    now_s: float = 0.0
    enabled: bool = True
