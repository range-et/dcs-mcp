_A = CapabilityStatus.AVAILABLE
_N = CapabilityStatus.NOT_IMPLEMENTED

CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        id="axis.analyze",
        status=_A,
        platforms=(ANY_PLATFORM,),
        phase=0,
        summary="Diagnose range, rest noise, and center offset from a recorded axis file.",
    ),
    Capability(
        id="dcs.locate",
        status=_A,
        platforms=(ANY_PLATFORM,),
        phase=0,
        summary="List DCS Saved Games folders, read-only. Auto-discovery needs Windows.",
    ),
    Capability(
        id="dcs.session",
        status=_A,
        platforms=("win32",),
        phase=3,
        summary="Exploration: start DCS straight into one SP mission, unpause, observe, quit.",
    ),
    Capability(
        id="devices.list",
        status=_A,
        platforms=("win32",),
        phase=1,
        summary="List WinMM or verified TX16S HID controllers; DCS GUID mapping is provisional.",
    ),
    Capability(
        id="devices.read",
        status=_A,
        platforms=("win32",),
        phase=1,
        summary="Read all seven axes and 26 buttons from the verified TX16S HID layout.",
    ),
    Capability(
        id="axis.sample",
        status=_A,
        platforms=("win32",),
        phase=1,
        summary="Record a bounded live axis sample from a connected controller.",
    ),
    Capability(
        id="bindings.audit",
        status=_N,
        platforms=(ANY_PLATFORM,),
        phase=1,
        summary="Resolve effective bindings from defaults plus .diff.lua overrides.",
    ),
    Capability(
        id="bindings.audit-export",
        status=_A,
        platforms=(ANY_PLATFORM,),
        phase=1,
        summary="Find exact-combo conflicts in a point-in-time DCS Make HTML export.",
    ),
    Capability(
        id="bindings.edit",
        status=_N,
        platforms=("win32",),
        phase=2,
        summary="Preview, apply, and restore binding changes with backups and recovery.",
    ),
    Capability(
        id="bindings.plan-v2",
        status=_A,
        platforms=(ANY_PLATFORM,),
        phase=2,
        summary="Preview reference-bound edits to existing binding tables; apply needs DCS closed.",
    ),
    Capability(
        id="telemetry.snapshot",
        status=_A,
        platforms=("win32",),
        phase=3,
        summary="Read ownship observations from DCS-BIOS, with supplementary Lua for gaps.",
    ),
    Capability(
        id="cockpit.action",
        status=_A,
        platforms=("win32",),
        phase=4,
        summary="Explicitly opted-in lighting only; no held inputs or automatic toggle retries.",
    ),
)

_BY_ID = {c.id: c for c in CAPABILITIES}
