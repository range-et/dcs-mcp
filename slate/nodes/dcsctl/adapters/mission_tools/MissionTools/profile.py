@property
def profile(self) -> Path:
    value = self.store.settings().dcs_dir
    if not value:
        raise InvalidInputError("Configure a DCS profile first.")
    return Path(value)
