# Hardware session: 2026-11-18

The owner confirmed SE's multi-button output matches the existing F-14 AP design:
UP 17; MIDDLE 16+18+19; DOWN 15+18+19+20. Keep the radio configuration unchanged.
Source rationale: sibling dcs repository, docs/tx16s-layout.md, refined profile.

Initial WinMM samples are not valid proof of broken sticks or incorrect calibration:
one capture mixed sticks; a right-only capture showed no substantial movement through
that API. The deployed radio exposes seven axes, while WinMM reports only six and
its r/u/v fields do not map directly to DirectInput rotation names.

A direct HID read verified the radio descriptor and all seven axis fields, 26 buttons
and battery field. The new explicit tx16s-hid backend reads X/Y/Z/RX/RY/RZ/Slider1
with native range 0–2048. Unknown descriptors and malformed reports are refused.
This is software/USB evidence, not a completed isolated physical sweep or DCS test.
No radio, DCS input, Touch Portal or TrackIR settings were changed in this work.

Continue with the owner's preferred in-game checks; isolated sweeps can now use the
HID backend when useful. Avoid changing working controls to compensate for reader limits.

## F-14 owner-observed flight checks

The owner confirmed stationary pitch/roll/rudder response, tablet console-lighting
cycling, straight taxi, successful takeoff and satisfactory basic airborne handling.
Parking brake ON explained shuddering without rolling; releasing it allowed taxi
and takeoff. The cause of the earlier runway veer is not independently established.

Wing sweep remains unresolved. RS back/centre/forward produced buttons 21/22/23
in HID reads, and the owner confirmed the corresponding live DCS assignments.
The owner manually moved the emergency sweep handle before takeoff. In flight,
the owner reported no response to RS aft/auto, reported the emergency-handle guard
closed, and reported no improvement after MASTER RESET. Exact handle engagement,
sweep mode and angle were not verified; attempted BIOS sweep fields were unobserved.
Do not mark sweep accepted or change radio mappings on this evidence alone.
The owner requested deferring this fault and proceeding to P-51D checks.

Final parked F-14 follow-up: the owner reported reversed Touch Portal parking-brake
feedback. The existing page's presentation was corrected to raw OFF = SET and
raw ON = RELEASED, with explicit labels and no toggle-command change. The page
builder now retains the correction. The installed page was backed up and patched
with Touch Portal fully closed, then the app was restarted. The owner confirmed
the display now matches the brake state in the F-14 and requested graceful shutdown.

## P-51D owner-observed parked checks

In Take Off Batumi, the owner confirmed cockpit pitch/roll/rudder response,
SB flap positions UP / 20 degrees / DOWN, LS propeller-control lever movement
with forward giving maximum RPM setting, and RS coolant CLOSE / AUTO / OPEN.
These are owner visual checks; engine RPM response under load was not tested.
The owner also confirmed the Landing Light tablet-to-cockpit and cockpit-to-tablet
round trip. The installed Mustang page has Landing Light but no cockpit dimmers
or second lighting page; the earlier request to test those dimmers was mistaken.
The owner subsequently confirmed being airborne and satisfactory gentle pitch/roll
handling, establishing successful takeoff and basic airborne control. The separate
taxi/brake response was not unambiguously confirmed.

The owner reported SA gear-up also firing guns and corrected the binding in DCS.
Readback of the saved TX16S P-51D diff confirms Gun fire retains JOY_BTN7 and now
explicitly removes JOY_BTN1; Landing Gear Up retains JOY_BTN1. Preserve this fix
in future generated profiles. Fresh-load conflict verification remains pending.
