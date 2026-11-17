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

The original runtime checks did not change profiles. The subsequent controls repair
below changed selected input/page files with backups. DCS-BIOS, Export.lua, radio
firmware/calibration and TrackIR configuration remain untouched.

## Controls repair, 2026-11-17

The owner explicitly requested preservation of pitch JOY_Y, roll JOY_RX, rudder JOY_X,
and throttle JOY_Z, and unattended testing. Existing inversion, curves and Mustang
auxiliary axes were preserved. The owner subsequently disconnected the TX16S to sleep;
full sweeps, physical button checks and reconnect acceptance are deferred.

- DCS Make HTML showed four F-15C conflicts: buttons 1/2 also fired/released weapons,
  button 3 also locked targets, and button 4 also changed weapons. Added explicit
  removals of those defaults while retaining the owner's intended assignments.
- Current Heatblur F-14 entry.lua registers the pilot input profile as `F-14`, while
  the owner's file was in `F-14B`. The game's export showed only default axes.
  Copied that profile to `F-14/joystick` after checking every command hash against the
  native export. Existing F-14B and F-14BU files remain intact.
- The installed Mustang joystick default also assigned weapon release to button 2.
  Added its explicit removal, preserving the owner's button 8 assignment and axes.
- Backups under Saved Games/DCS/dcsctl/backups: `tx16s-1794896161` and
  `tx16s-p51-1794896435`. Manifests record before/after hashes. The new F-14 file has
  no predecessor; rollback removes only that newly created file after checking its hash.

Touch Portal 4.7 uses DCS-COINS plugin version 5. Fixed 135 malformed event references
across F14 and the two FC3 pages; the installed plugin defines `kID` for these events,
but the pages stored the identifier as `kPID`. Three F-14 dimmer buttons now choose
0/8 from actual BIOS state and require the aircraft connection state, instead of
maintaining unsynchronised local toggle variables. Desktop editor parsing was checked.
Backup: `touchportal-1794895553` in the same backups directory. The page repair is
idempotent and audited against installed plugin definitions; no third-party assets
are included in this repository. Separate page-builder sources outside this repository
have not been updated; redeploying those sources could undo the installed repairs.

Touch Portal reports **Device Not Connected**. Its desktop preview is not proof of
live tablet feedback. End-to-end tablet press/feedback and held-key release remain
unverified. TrackIR's saved DCS profile uses F1 center, F9 pause and F7 precision;
these overlap Touch Portal camera shortcuts and require a deliberate hotkey choice
before claiming conflict-free coexistence. No TrackIR hotkeys were changed.
