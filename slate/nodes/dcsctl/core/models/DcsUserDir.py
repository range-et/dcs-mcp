class DcsUserDir(StrictModel):
    """A DCS Saved Games directory such as ``DCS`` or ``DCS.openbeta``."""

    name: str
    path: str
    has_input_config: bool
    input_profiles: tuple[str, ...]
    """Subdirectory names under ``Config/Input`` (for example aircraft profiles)."""
