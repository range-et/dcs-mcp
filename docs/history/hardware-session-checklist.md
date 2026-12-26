# Joint hardware and DCS check session

Prepared after the controller-free software work on 2026-11-17. All boxes below
remain unverified until performed together. Allow roughly 45–60 minutes; start with
F-15C and stop to diagnose a failed layer before moving on.

| Check | Owner action | Expected result / evidence |
| --- | --- | --- |
| [ ] Connect devices | Connect TX16S, open the Touch Portal tablet and desktop app, start TrackIR. | Record detected device identities, app versions and tablet connection state. No duplicate controller identity. |
| [ ] TX16S raw inputs | Leave sticks at rest, then move one axis at a time through its full travel; tap each intended button once. | Record bounded samples: rest noise, range, direction, button numbers. Pitch JOY_Y, roll JOY_RX, rudder JOY_X, throttle JOY_Z stay mapped as saved. |
| [ ] Reconnect identity | With DCS closed, unplug/reconnect TX16S and repeat enumeration and a short sample. | Same device/profile association; no phantom duplicate or lost binding. |
| [ ] F-15C Controls | Open Controls, move each axis, inspect tuning and generate a fresh Make HTML export. | Correct axes and directions; existing inversion/tuning preserved; audit matches this new snapshot. Old HTML exports are not current acceptance evidence. |
| [ ] F-15C flight | Enter a single-player free-flight mission; move each control gently and test intended non-weapon buttons. | Aircraft responds to the intended axis/button once; no unwanted default fire/release/lock/weapon-change assignment. Record any wrong direction or duplicate action. |
| [ ] TrackIR coexistence | Test centering, pause and precision while observing DCS camera behavior. | Resolve F1/F9/F7 shortcut collisions together before choosing replacement hotkeys. Head tracking and camera commands do not compete. |
| [ ] Touch Portal round trip | Press one non-momentary cockpit control on the tablet, then change it in the cockpit. | Cockpit follows the tablet and tablet follows observed state; no optimistic-only feedback, double toggle or stale indicator. Record page and button. |
| [ ] F-14 pilot profile | Enter F-14 pilot seat, inspect Controls and move axes. | Current F-14 profile loads the intended TX16S bindings; pitch/throttle inversion and all saved tuning remain as intended. |
| [ ] F-14 lights | Starting from a noted state, use each repaired dimmer from tablet and cockpit; test both directions and an already-matching request. | BIOS observation, visible cockpit and tablet agree; intermediate positions settle; matching requests do not toggle. Restore starting state. |
| [ ] P-51D controls | Check axes and intended buttons in Controls and a single-player mission. | Custom curves preserved; intended direction/range; JOY_BTN2 does not trigger the removed conflicting default. |
| [ ] Disconnect behavior | While stationary in a suitable single-player mission, disconnect/reconnect the tablet and pause/unpause DCS. | Disconnected/stale state is clear; no queued surprise action or stuck input. Resume only after fresh matching state. |
| [ ] Restore rehearsal | Together choose one small reversible binding change; preview, apply with DCS closed, test, then close DCS and restore. | Exact original bytes restored; fresh export and physical behavior match the starting setup. |
| [ ] Exit and record | Exit DCS normally. | Owned session exits cleanly, evidence is saved, and only checks actually passed are marked complete. |

For each failure, capture: aircraft/seat, session and time, device/button/axis, expected
result, raw input observed, DCS binding observed, BIOS value observed, tablet state,
and recovery. This separates hardware input, mapping, game state and feedback faults.
Keep screenshots/logs and native exports local; publish only sanitized findings.

Existing setup backups are under Saved Games/DCS/dcsctl/backups. Do not overwrite a
known-good backup or redeploy generated Touch Portal pages before checking that their
source includes the local event-ID and feedback repairs. Physical tuning decisions
wait for these measurements; software-only tests do not establish hardware acceptance.
