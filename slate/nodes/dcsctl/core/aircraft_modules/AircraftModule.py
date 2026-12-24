@dataclass(frozen=True)
class AircraftModule:
    name: str
    aircraft: frozenset[str]
    native: tuple[tuple[str, str], ...]
    lights: tuple[tuple[str, str, int, int], ...]
    toggle_lights: bool = False
    verified_gear: bool = False
    throttle_axis: str = "axis_a2004cdnil"
    throttle_label: str = "Throttle Both"
