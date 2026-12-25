class TrackIRHotkey(StrictModel):
    action: str
    combo: str
    enabled: bool = True
    trap: bool = True
