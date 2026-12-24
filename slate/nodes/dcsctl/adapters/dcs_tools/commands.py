def commands(profile: Path, aircraft: str) -> tuple[catalog_tools.Tool, ...]:
    return catalog_tools.inventory(profile, aircraft)
