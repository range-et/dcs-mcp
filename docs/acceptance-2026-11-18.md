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
