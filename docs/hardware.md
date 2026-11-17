# Owner's setup

Observed on Windows on 2026-11-17. This is an inventory, not a calibration certificate.

| Item | Evidence | Remaining verification |
| --- | --- | --- |
| RadioMaster TX16S | Owner called it “ts16s”; Windows OEM name `Radiomaster TX16S Joystick`, VID 1209 / PID 4F54. WinMM exposes six axes (x, y, z, r, u, v), range 0–65535, 26 buttons, no POV. | Firmware, radio model/mixes, physical axis mapping, full sweeps and rest noise, duplicate-device and replug identity. |
| Touch Portal | Owner confirms use and connection; TouchPortal process running/responding. | Plugin/version, active pages, keyboard versus DCS-BIOS routing, conflicting buttons and held-input release. |
| TrackIR 5 | Windows PnP reports device present. | Software version, center/pause hotkeys, camera tracking during the control test. |
| DCS World standalone | Registry install found; build 2.9.31.29434. Default Saved Games profile contains DCS-BIOS. | Steam and alternate profile paths are untested. |
| DCS-BIOS | Live metadata reports `0.8.2 `; installed JSON definitions loaded. TCP 7778, UDP multicast 239.255.50.10:5010. | Other releases/forks and network interfaces. |
| Existing bindings | Six saved diff files parsed without evaluation: Default, F-14B, F-14BU (joystick and keyboard), F-15C, P-51D. | Effective defaults plus overrides compared against the Controls screen. |

The DCS joystick filename contains a GUID, but no verified mapping from that GUID to
the WinMM slot exists yet. VID/PID/name cannot distinguish two identical controllers.
WinMM is a provisional diagnostic backend, not the final stable identity decision.

Touch Portal and TrackIR were left installed and running. No Touch Portal profile,
DCS-BIOS file, Export.lua, radio calibration, or user binding file was changed by the
live runtime checks. Functional coexistence still needs the owner's button/input check.
Monitor/DPI, Windows edition/build, and the owner's preferred control layout remain open.
