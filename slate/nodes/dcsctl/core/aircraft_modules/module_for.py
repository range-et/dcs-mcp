def module_for(aircraft: str) -> AircraftModule | None:
    """Unknown aircraft never inherit another module's commands."""
    return next((module for module in MODULES if aircraft in module.aircraft), None)
