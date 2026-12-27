# Local acceptance — 2026-11-17

DCS World standalone 2.9.31.29434, installed DCS-BIOS reporting `0.8.2 `, Windows,
RadioMaster TX16S connected, TrackIR 5 present, Touch Portal running. Tests used the
installed Syria Free Flight single-player missions. No mission or proprietary binding
assets are included in the repository. Raw events and game screenshots remain local
under `.git/acceptance/` and are not part of a release.

| Aircraft | Lifecycle and telemetry | Bounded lighting check |
| --- | --- | --- |
| F-15C | Launched, loaded, unpaused, TCP/UDP telemetry received, game screenshot, paused and gracefully exited. | Installed FC3 definitions have no inputs. One supplementary `Export.LoSetCommand(175)` nav-light toggle was confirmed by DCS-BIOS output changing 0→1. Restoration was requested but not confirmed in that run. |
| P-51D-30-NA | Launched P-51D mission, unpaused, observed aircraft, game screenshot and graceful exit. | DCS-BIOS `COCKPIT_LIGHTS` 0→65535 confirmed, then 65535→0 restoration confirmed. |
| F-14B pilot | Launched, unpaused, TCP and UDP telemetry, game screenshot, paused and gracefully exited. | `PLT_LIGHT_INTENT_CONSOLE` was already 8; no command sent. Subsequent fresh confirmation timed out. Action acceptance remains open. |

F-14 telemetry reported altitude 45 ft; “unpaused” does not establish airborne flight.
Paused snapshots returned no data with unobserved fields rather than invented zeros.
All owned DCS runs exited; no DCS process was force-killed.

## Findings incorporated

- Windows text output translated request newlines into CRLF, which the strict hook
  rejected. The sender now emits ASCII bytes with LF.
- Installed DCS-BIOS sends multicast using the default OS route. Loopback-only
  membership received no data; receiver membership now uses that default route.
- A command confirmation must wait for the requested value, not merely the first old
  value after connection. Reads remain bounded to 60 seconds and toggles are not retried.
- Unchanged exports may be infrequent: the conservative one-second freshness limit
  can refuse otherwise valid controls. The F-14 result demonstrates this limitation.

## Gate status

Gate A is open: effective defaults resolution and Controls-screen comparison remain.
Gate B is open: no user binding edit/restart/physical-input acceptance was performed.
Gate C has runtime evidence above, but installer restoration, complete failure cases
and functional Touch Portal/TrackIR coexistence remain open. Gate D is limited to the
lighting checks stated above; no general autopilot, flight or combat automation exists.

## Automated validation

At PR #40's implementation head `b84e681`, hosted
[CI run 44027351815](https://github.com/range-et/joker_2/actions/runs/44027351815) (historical pre-rename URL)
passed all six jobs: Windows/Linux on Python 3.12/3.14, Lua lint and the existing axis
mutation campaign. The checks include strict typing, lint/format, branch coverage,
wheel/sdist build and isolated wheel installation with its packaged Lua resource.
Local Windows: 257 tests passed, 92.55% coverage. Local Linux: 256 passed, one
Windows-only skip, 91.60% coverage. Expanded mutation testing of the new parser,
transaction and action modules remains issue #7; the existing campaign only covers axes.

## Repeatable acceptance protocol

### Subsequent controls and lighting repair

The production `set_light` implementation passed an F-14B single-player run with
DCS-BIOS 0.8.2: 8→0 confirmed (18 frames), 0→8 confirmed (381 frames), then 8→8
confirmed without sending a command (377 frames). The owned DCS process exited
gracefully. A separate continuous-stream diagnostic observed the intermediate dimmer
values and restoration. These supersede the earlier inconclusive F-14 lighting row.
Waiting on the same subscription across the send avoids missing the change; opening
a fresh subscription can still wait for an infrequent full-state refresh.

Local validation after repairs: 277 tests passed, 92.98% branch coverage, strict
mypy and Ruff passed. Synthetic tests cover intermediate dimmer values, no-op requests,
stale/missing observations, session changes, no automatic retries, Touch Portal event
repair/idempotence, and native input-export conflict detection.

See [hardware.md](../hardware.md) for backed-up local controls/page repairs. Native export
identified real F-15C conflicts and the obsolete F-14 profile folder. Physical acceptance
is still open: the owner requested unattended tests, then disconnected the TX16S.
No full-travel calibration, reconnect result, or tablet round trip is claimed.

### Procedure

The subsequent journalled hook installer was exercised on the owner's profile with
DCS closed: install, repeat install, uninstall/restore and reinstall. SHA-256 comparison
confirmed all 250 unrelated files under Scripts unchanged. The pre-existing prototype
hook was restored byte-for-byte by uninstall; managed installation uses packaged LF
line endings. The current hook is installed with its predecessor backed up. This check
did not launch DCS or retest external applications. Synthetic tests also cover upgrades,
interrupted installs/restores, damaged backup/payload refusal and external edits.

The managed hook then passed `dcs session --preset f15c-syria --hold 0`: loading at
28.4 seconds, briefing at 144.6, unpaused simulation at 146.6, 28 TCP frames and 28 UDP
frames identifying F-15C, graceful exit at 171.4 seconds. Events contain UTC timestamps
and elapsed time. No TX16S/tablet operation was required. Latest local validation:
301 tests, 93.10% branch coverage, Ruff and strict mypy passed. Lifecycle mutation
testing is now part of the mandatory CI gate; the BIOS exploratory campaign and its
unresolved outcomes are recorded in mutation-review-2026-11-17.md.

## Controller-free binding-plan follow-up

Version 2 adds reference-hash-bound table insertion/replacement/removal, validated
binding lists and filters, and new-conflict refusal. A read-only F-15C preview against
the owner's TX16S file preserved all parsed binding values; the live file bytes were
unchanged. Evidence is kept locally in `.git/acceptance/writer-v2-preview.json`.
Synthetic tests cover preview/apply/restore, stale references, unrelated Unicode/CRLF
preservation, implicit-array refusal, and coexistence with the hook installer journal.
Native export references can now be printed as text or Markdown by category.

Validation: 363 tests, 93.22% branch coverage, Ruff and strict mypy. No controller or
tablet checks were attempted in this follow-up. Full default resolution and mutation
review remain open; these changes do not pass the physical acceptance gates.

Record OS/build, DCS/build, module/seat, BIOS version and definition hashes, controller
identity, tools/versions, display/DPI, session ID, mission, and test timestamps. Keep
screenshots and raw logs local by default. For each test record expected result,
observed result, pass/fail/unverified, recovery and remaining differences.

1. Enumerate controllers; compare axis/button names with Windows and DCS. With the
   owner operating hardware, collect rest and full-range sweeps, replug and repeat.
2. Compare effective bindings and modifiers with DCS Controls. Include TrackIR and
   Touch Portal hotkeys. An override-only listing cannot pass this step.
3. Preview a small approved controls change, save byte hashes, apply while DCS is
   closed, restart and test physically, close DCS, restore and compare original bytes.
4. Launch one SP mission. Record briefing/unpaused/paused states, TCP/UDP snapshots,
   screenshot and one non-momentary control with before/after/restoration evidence.
5. Exercise Touch Portal and TrackIR during observation. Confirm no competing controls,
   callbacks or stale/held inputs. Disconnect/reconnect only with owner participation.
6. Exit gracefully. Record timeout/error cleanup separately from successful acceptance.
