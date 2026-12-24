class BiosCatalog(StrictModel):
    aircraft: str
    modules: tuple[str, ...]
    controls: tuple[BiosControl, ...]
    definition_hashes: dict[str, str]
