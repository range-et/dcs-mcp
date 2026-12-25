class ControlEntry(StrictModel):
    control_id: str
    aircraft: str
    source: str
    identifier: str
    interface: str
    label: str
    category: str
    bindings: tuple[str, ...] = ()
    value_hint: str = ""
    unavailable: str = ""
