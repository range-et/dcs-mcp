@dataclass(frozen=True)
class AircraftCapabilities:
    aa_radar: Literal["bvr", "wvr", "none"] = "bvr"
    has_cms: bool = True
    has_rwr: bool = True
    carrier_capable: bool = False
    aar_type: Literal["boom", "drogue", "none"] = "none"
    has_autothrottle: bool = False
    is_warbird: bool = False
    armed: bool = True
    ag_capable: bool = True
    sensor_note: str = ""
