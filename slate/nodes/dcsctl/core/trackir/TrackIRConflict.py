class TrackIRConflict(StrictModel):
    hotkey_action: str
    combo: str
    trap: bool
    control_label: str
    control_category: str
    severity: str
