# Chat MVP verification: 2026-11-24

Development used one medium-reasoning implementation agent supervised by the parent.
The parent implemented/reviewed the native Lua panel and independently exercised
the desktop UI and cloud connection.

## Desktop and cloud

- Opened the Windows Tk companion at its default size; initial smoke testing found
  an evaluated Tk annotation crash and clipped composer. Both were corrected.
- Opened Settings, selected OpenRouter, entered a session-only credential, saved,
  and sent a short simulator greeting request from the composer.
- Observed a visible assistant reply about DCS aircraft systems, procedures,
  tactics, mission planning and troubleshooting. No action was sent to DCS.
- Independently scanned the QA SQLite database for the supplied credential: absent.
  QA conversations use a separate temporary home, not the default user's history.
- A preliminary direct free-router request at 256 output tokens ended at its
  length limit with no text. The app's 1024-token request returned visible text.
  Free-router model selection varies; this is not a fixed-model quality benchmark.
- Closed the QA process to release the Windows console-entrypoint lock, then
  successfully ran `uv sync --locked` after dependency metadata changed.

## Native DCS panel

Lua 5.1 harness checks cover composing/submitting/dismissing, passive replies while
hidden, wrong reply IDs, timeouts, mission stop and release after callback errors.
Installer test verifies independent chat/bridge journals and restoring a prior
chat hook. The Window/EditBox/Button API signatures were inspected in the local
DCS dxgui bindings; no proprietary assets were copied into this repository.

Installed the native hook into `Saved Games/DCS` and launched DCS 2.9.31.29434
with the F-15C Syria Free Flight mission. Entered the cockpit and confirmed the
lifecycle bridge reported an F-15C simulation; paused it for the physical-input
check. DCS loaded the chat hook without a reported chat error and detected TrackIR.

The initial Ctrl+Shift+Y default conflicts with DCS's built-in chat toggle. Changed
the source default and live profile configuration to Ctrl+Shift+J, then reloaded
the flight with that configuration present before startup. On the subsequent
keyboard-only run, installed the updated source while DCS was closed and observed
`[dcsctl chat] ready; shortcut=Ctrl+Shift+J` in the live DCS log.

Automated keyboard injection did not visibly trigger even DCS's ordinary Escape
menu, so it cannot establish whether the chat shortcut or keyboard isolation works.
The user performed the physical keyboard sequence in the paused F-15C cockpit
and reported "all works": Ctrl+Shift+J opened the panel, typing `hello test`
entered text without submitting, Escape closed it, and F2 then F1 switched to
the external view and back. This verifies the reported open/type/close behavior
and view-key recovery after closing. It does not establish that every aircraft
binding was suppressed during typing, or behavior while the simulation advances.

At the user's request, stopped the
TrackIR process before the keyboard-only relaunch because their tracking was buggy;
TrackIR coexistence is deferred. No flight controller is connected, so joystick/
HOTAS continuity is also untested.
TrackIR detection alone is not proof of uninterrupted tracking. Built-in menu/chat
coexistence, a detailed native visual review and frame-time acceptance remain open.

### Native send failure and correction

The first live send reported `System: local write failed.` The complete message
was present in `native-request.txt.tmp`, but the hook rejected the writer's
falsy return value before publishing the request. The companion received nothing.

Changed the hook to close and read back the bounded temporary file, compare it
with the intended bytes, then publish and verify the final file. Regression tests
reproduced the successful-write/no-return failure before the fix and now pass;
additional checks reject partial writes and failed publication while retaining
the draft and allowing a retry. All 38 chat tests pass, with Ruff clean for the
changed test file. Installed the corrected hook with DCS closed and verified the
installed file's hash matches the tested source.

Live retest passed: the user sent `hello` from the native panel, reported
`awaiting companion/assistant`, and the companion queued the exact message.
The supervising assistant answered through `ChatStore.reply`; the companion saved
both messages and published the response. A live screenshot showed the complete
assistant reply in the native DCS panel, beginning `Hello, pilot! I received your
in-game message.` The hook consumed the response file. This verifies the native
request/companion/supervised-relay/response/display path. This run used the relay,
not OpenRouter; the earlier desktop OpenRouter check is separate evidence.

### Automatic OpenRouter connection

Selected `openrouter` with model `openrouter/free` in the running companion and
entered the user-provided credential in its masked, memory-only field. A successful
cloud response was saved automatically. This first request was a replay of the
previous `hello`: saving settings recreated the mailbox and forgot its consumed ID.
Corrected the source to retain the mailbox for the same profile, with a regression
test proving settings changes do not replay the consumed request. The corrected
code was loaded in the subsequent Needle-enabled companion restart. All 39 chat tests passed;
the changed Python files pass Ruff, and the UI module passes strict mypy.

The user then tested a fresh in-game message and confirmed `works!` after being
asked to verify the automatic reply in the native panel. This is user-confirmed
end-to-end acceptance of the native panel/companion/OpenRouter/reply-display path,
without a supervising assistant supplying the response. The exact fresh prompt
and response were not independently captured in this final check.

## Needle

Real `cactus-compute==4.2.7` inference ran on Windows, with usage telemetry disabled
for this check. The landing-gear tool schema produced `landing_gear(state="up")`
for `landing gear up`, confidence 0.7976, no suppressed calls, and no grounding or
negation flags. This establishes one inference example, not general routing accuracy.
The adapter also requires exact phrase grounding and only returns a proposal.
After setting the provisional proposal threshold to 0.75, the actual application
adapter returned `Proposal(action='landing_gear', state='up')` in a second live run.

### Local commands with cloud fallback

The user explicitly selected recognition-only testing. Installed the optional
dependency and restarted the companion with `uv run --extra needle`, selected
`router=needle` with `backend=openrouter`, and restored the session-only key.
Archived the already-answered native request before restart to avoid replaying it.

Real inference exposed an inconsistent result for the shorter `gear up` phrasing.
Canonicalizing the six already-allowlisted phrases before inference corrected it:
`gear up/down`, `landing gear up/down`, `raise landing gear`, and `lower landing
gear` all returned the requested state. Warm calls took about 0.05–0.08 seconds in
this run; initialization ranged from 0.47 to 2.08 seconds across two processes.
These are smoke observations, not latency guarantees. Explanations, negations and
compound commands bypass local inference and fall through to OpenRouter.

Regression checks cover canonicalization, no cloud call for an accepted local
proposal, cloud fallback for complex text and missing model dependencies, and
the existing confidence/grounding checks. All 41 chat tests pass; changed Python
files pass Ruff and strict mypy. The user subsequently confirmed all three native
routes: gear up/down showed Needle proposals and the flaps question received a cloud
explanation. This acceptance was recognition-only; live execution is a separate check.

## Automated checks

Final parent-run full suite: 436 passing tests and 92.00% total coverage.
The implementation agent also verified clean Ruff formatting/lint and strict mypy,
plus successful wheel/sdist builds. The native hook was verified present in the wheel.

## Live F-15C gear execution

The user subsequently authorized actual gear operation. Added explicit commands
430/431, session-bound requests, fresh gear-position confirmation and opt-in Settings.
A separate copy of Syria Free Flight started at 115 m/s true airspeed for this check.
The application backend using real Needle first observed gear position 0 -> 1 -> 0,
with correlated hook acknowledgements and verified replies. The user then sent both
commands through the native panel and confirmed both replies. The companion history
contains both verified responses; final telemetry showed gear position 0 and paused=true.
No TrackIR or physical flight-controller compatibility claim is added by this test.

## Expanded command adapters

The user requested FC3, P-51 and F-14 commands, including pilot and RIO/Jester.
Installed BIOS inventories contain 107 input controls for P-51D/TF-51D and 443 for
F-14A/B/BU. These counts describe advertised controls, not individually flown tests.
The new generic adapter supports all five installed interface types and a bounded
press wrapper. Verification distinguishes a control position from the aircraft effect.
Resolved FC3 key bindings and Heatblur proxy commands use the supplementary bridge.
See aircraft-commands.md for syntax and remaining limitations.

All ten FC3 profiles were exported successfully against DCS 2.9.31.29434, including
its lowercase and MiG-29-specific input unit aliases. The separate GUI Lua context
needed the same profile-cache initialization used by AdjustControlsDialog.
In the slow F-15C test mission, `do Airbrake On` and `do Airbrake Off` dispatched
through the application chat backend. DCS-BIOS reported the right speed-brake value
near 65272 after extension, 17153 during retraction, then a fresh 196/65535 reading.
This demonstrates movement and near-retracted position, not an exact zero guarantee.
Replies correctly remained sent/effect-unverified because this generic adapter has
no automatic system-effect verifier. The aircraft was paused after sampling.
The final updated hook was installed with DCS closed, then all FC3 catalogs were
exported at the main menu. Companion execution settings are enabled for the test
profile. Desktop window activation timed out on both the initial and recovery attempt,
so the memory-only OpenRouter credential could not be restored automatically.
The companion was restarted for the final changes; its key needs to be re-entered. P-51/F-14 expanded interfaces and Jester were not live-tested in this turn.

Final expanded-command checks: 585 tests pass with 91.86% coverage, with clean Ruff
and strict mypy. Regression tests cover explicit axis values, native aircraft
switch invalidation, and transient Windows status-file publication failures. The
updated hook was installed with DCS closed and DCS restarted at the menu. All 16
configured native profiles exported successfully, including P-51 and F-14. Their
JSON catalogs include unsupported binding reasons. None of the new axis commands
were flown. Local commands need no API key; cloud replies require re-entry of the
memory-only key after the companion restart.

## Joker 2 validation and interaction update

The user requested the name Joker 2, repeated-message focus retention, a shortcut
conflict check, full unit coverage, schema checks, mutation testing and a PR.
Desktop and native titles now use Joker 2; `joker2` is the preferred launcher and
`dcs-chat` remains compatible. Existing local data locations are preserved.

Both input fields retain focus after Send. A pending native request preserves the
next draft instead of submitting twice. Escape/hide/click-outside release keyboard
capture, and replies never reclaim focus. The simulation keeps running: no automatic
pause/unpause was added. Timeout wording now reports an unknown outcome rather than
incorrectly implying no action occurred.

The former Ctrl+Shift+J registration did not modify DCS bindings, but inspection found
an exact Right Ctrl+Right Shift+J assignment for CDNU Key J in the installed F-14BU
RIO keyboard profile. The user selected Ctrl+Alt+J. Source and live hotkey configuration
were updated; DCS restarted at the menu and logged the new shortcut. The desktop
process title was observed as Joker 2. The focus changes have Lua/Tk regression tests,
but have not yet received a new physical keyboard acceptance pass in flight.

### Unit tests and schemas

- Windows / CPython 3.12.13: 745 passed, 100% measured Python statements and branches.
- Linux container / CPython 3.12.12: 744 passed, one Windows known-folder integration
  skip, 100% measured Python statements and branches.
- 3,260 statements and 1,184 branches measured. Existing platform/integration exclusions
  remain; no coverage exclusions were added to reach the target. Lua hooks are executed
  under Lua 5.1 tests but are not included in the Python coverage percentage.
- CI now requires 100% coverage. Strict mypy, Ruff lint/format and Lua lint pass.
- All Pydantic boundary models publish valid Draft 2020-12 JSON schemas. Companion
  tests cover serialized round trips, unknown fields, strict permissions, bounds,
  frozen settings, and refusal of injected proposal authority.
- Wheel/sdist build and isolated Windows Python 3.14 wheel smoke checks pass; packaged
  native hook contains Joker 2 and Ctrl+Alt+J.

Coverage testing found and fixed independent chat-hook installation journals being
mistaken for binding-transaction journals. Additional tests cover filesystem and OS
failure paths, bounded telemetry, stale sessions and request replay. Proven unreachable
parser handling was removed and ancestor iteration was made explicitly bounded.

### Mutation tests

Linux / CPython 3.12 / mutmut 3.8.1, isolated copies with no live DCS inputs:

| Campaign | Total | Killed | Survived | Timeout |
| --- | ---: | ---: | ---: | ---: |
| Core axis, lifecycle, chat recognition (CI gate) | 260 | 260 | 0 | 0 |
| Catalogue actions | 662 | 432 | 229 | 1 |
| Native commands | 419 | 301 | 117 | 1 |
| Command routing | 547 | 348 | 199 | 0 |
| Expanded adapters total | 1,628 | 1,081 | 545 | 2 |

The expanded campaign initially killed 1,036 mutants. Nineteen semantic regressions
killed 45 more: absolute-state negative/zero bounds, independent aircraft/control
freshness, separate aircraft/session release checks, and exact native profile/session
forwarding. Its two timeout mutants turn bounded event waits into indefinite waits;
timeouts are not counted as kills. The remaining 545 survivors mix diagnostic changes
with behavior gaps and have not been classified as equivalent. This expanded campaign
is **not a passing mutation gate** and remains follow-up work.

To reproduce the gated campaign, use the repository's `uv run mutmut run` on Linux.
The exploratory copy instead sets `only_mutate` to `catalog_actions.py`,
`native_commands.py`, and `command_chat.py` under `src/dcsctl/adapters`, with test selection
`test_catalog_actions.py`, `test_native_commands.py`, `test_command_chat.py`, and
`test_command_mutations.py` under `tests`. No mutants were excluded as equivalent.

### Completed survivor review

The figures above are the historical pre-review baseline. The follow-up reviewed
all 545 survivors and both timeouts, strengthened tests, and reran all 1,628 mutants
from a fresh cache. Final result: **1,479 killed, 149 survived, zero timeouts**.
Of the survivors, **27 are equivalent under documented assumptions** and **122
change observable diagnostic capitalization/formatting**. The latter remain
non-equivalent and are not counted as kills. No behavioral test gap remains in
this campaign's reviewed survivors.

The [individual review ledger](mutation-review/README.md) contains every original
non-killed mutant's exact diff, decision and test reference, all final outcomes,
source/test hashes, equivalence assumptions, and exact reproduction configuration.
One tentative equivalence was disproved: exported values need not carry timestamps.
A new regression now rejects the untimed observation mutant. Both former timeout
mutants are killed by tests requiring finite, bounded event waits.

Before the separate artwork addition, Windows Python 3.12 validation passes **860
tests** with the same **100% Python statement/branch coverage** (3,260 statements,
1,184 branches). Ruff and strict mypy pass. This work adds 115 test cases and
strengthens existing refusal assertions; it changes no production command adapter.
The core mutation gate remains unchanged, and the expanded campaign is still not
a 100% mutation gate. These tests do not add live-flight acceptance evidence.

### Joker-card program icon and package graphic

The package now includes original joker playing-card artwork, a 128-pixel PNG
window icon, and a Windows ICO with seven sizes (16 through 256 pixels). The README
shows the master graphic. The desktop app loads the icon from packaged resources
and sets a Windows taskbar identity; generation prompt and conversion provenance
are in `src/dcsctl/assets/README.md`. Wheel and source distribution both contain
the assets. A real withdrawn Windows Tk window loaded the PNG and ICO successfully.

Combined final validation: **866 tests pass on Windows Python 3.12** and **865 pass
with one Windows-only integration skip on Linux Python 3.14.3**, both at **100%
measured Python statement/branch coverage**. Ruff lint/format and strict mypy pass.
The existing companion and DCS processes were not restarted; the new icon appears
on the next companion launch. The generic Python console launcher's executable
file icon is unchanged.

### Live updated-app check and unattended DCS setup

Relaunched the companion from the updated checkout using the existing flight-test
history/profile. The live title bar initially showed a generic icon: setting Tk's
Windows default bitmap after `iconphoto` replaced the intended picture. Applying
the photo last fixes it. Visually confirmed the joker-card icon on both the main
window and Settings dialog, and strengthened the icon test to require that final
operation. The full Windows suite still passes all 866 tests at 100% measured
statement/branch coverage; Ruff and strict mypy pass.

Desktop focus was verified through real UI input, not a mocked widget: clicked
the composer once, sent `commands P-51D gear` and `commands F-14B gear` with Enter,
then `commands P-51D lights` with the Send button. All three catalogue replies
appeared. Subsequent text entered the composer without clicking back into it,
including after the Send-button click and after replies arrived. The Settings
dialog was closed without altering configuration. These were read-only catalogue
requests; no aircraft control was operated and no cloud call was needed. The
session-only OpenRouter key field was empty after relaunch.

Loaded F-15C Syria Free Flight and closed the briefing, leaving the cockpit paused
(`phase=simulation`, `aircraft=F-15C`, `paused=true`, `model_time=0`). The installed
chat hook hash matches the repository and DCS logged `shortcut=Ctrl+Alt+J` with no
chat-hook error. Automated Ctrl+Alt+J did not open the native panel; ordinary Escape
and F2 also had no visible effect. This reproduces the earlier injected-key
limitation and does **not** establish an in-game focus pass or a chat shortcut bug.
The user was AFK, so no physical-keyboard result is claimed. TrackIR remains out
of this test, and the paused flight is ready for the user's follow-up.

Physical check still required:

1. In the prepared cockpit, open Ctrl+Alt+J and send `commands gear`.
2. After the reply, type `commands lights` and send it without clicking the input.
3. Repeat using the Send button; verify typing still enters the input afterward.
4. Press Escape; verify F2 then F1 work again. Reopen chat and verify a second cycle.
5. When ready to fly, repeat while unpaused to verify no automatic pause and no
   unintended aircraft keyboard action while typing. Pause again afterward.

These catalogue messages work without an API key. Cloud replies require a
session-only key in Settings and are a separate check.

## Natural language and cloud fallback follow-up (2026-11-25)

Requests beyond the exact gear vocabulary now reach a separate Needle semantic
interpreter unchanged. Six typed action families cover lights, throttle, gear,
airbrake, flaps and browsing. Uncertain recognition can use OpenRouter tool
interpretation; both paths share audited aircraft mappings and execution guards.
Without a key, unresolved requests ask for clarification instead of raising an
API-key exception. The ready status distinguishes local-only and cloud fallback.

Windows validation: 1,034 tests pass, with 3,532 statements and 1,302 branches at
100% coverage. Ruff, formatting, strict mypy and wheel/sdist build pass. The
[focused mutation campaign](mutation-review/natural-language.md) killed all 18
selected mutants after two additional regression tests exposed independent guards.
The earlier expanded adapter campaign remains a distinct historical scope.

Real installed Needle inference returned low confidence for several common phrases;
the 0.75 execution threshold was retained. With a read-only F-15C context fixture,
`lights on` asked which lights, and `afterburner` asked which throttle setting.
These were actual model calls, with execution disabled. Cloud transport/proposal
validation and dispatch were tested with mocked HTTP and executors; no live paid
OpenRouter call or new in-flight light/throttle effect is claimed for this revision.

Joker 2 was restarted with the existing saved histories/settings. DCS was launched
and observed at the main menu, with a fresh bridge session. Aircraft execution still
requires a supported active flight and enabled command settings. No API key was
persisted. Clarifications currently require a complete follow-up action; a bare
`yes` does not confirm a pending proposal. Broad language accuracy and comprehensive
natural-language coverage of all catalogued controls remain future work.
