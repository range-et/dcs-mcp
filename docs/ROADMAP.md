# Roadmap

## Current scope and mission targets (2026-11-25)

Read [product-scope.md](product-scope.md) first. Joker is a DCS text CLI surfaced
through its chat window; a small LLM maps NLP to installed typed commands. Human,
terminal and MCP clients share commands, observations and execution. MCP is active
scope. A mission-level LLM can use the same interface to observe, decide and act.

The owner has expanded acceptance beyond a manually flown chat companion:

- Lower-end target: complete selected takeoff and landing training missions using
  Joker commands only; distinguish human-directed from agent-directed runs
  ([#64](https://github.com/range-et/dcs-mcp/issues/64)).
- Upper-end target: an OpenRouter/comparable agent enters the owner's "seldos"
  combat mission, collects telemetry, decides and issues commands, and attempts
  to shoot down a simulated drone ([#65](https://github.com/range-et/dcs-mcp/issues/65)).
  Exact mission file and conditions remain to select.
- Record objective simulator evidence, all interventions, telemetry and commands.
  Manual piloting or private test shortcuts do not establish a CLI-only pass.

One unattended F-15C cold-on-runway start, takeoff and two-waypoint flight passed
in stepped simulation on 2026-11-25. See the [evidence](mission-acceptance-2026-11-25.md).
Taxi, landing, real-time flight, repeatability and combat acceptance remain open.
Earlier manual-pilot/player-only restrictions are superseded.
Implement missing capabilities explicitly; preserve session, semantic and capability
checks. A first F-15C mission test need not await acceptance of every other aircraft.

Use [tracker #50](https://github.com/range-et/dcs-mcp/issues/50) for the sequential
feature backlog and feedback gates. Issues #51–#61 cover current implementation
slices; #43/#46–#49 cover integrated mission/procedure evidence. #62/#63 remain
deferred aliases/fine-tuning. Earlier controller phases below are historical and
separate; they do not gate the current text-interface workstream.

## F-15C cockpit test TODOs (2026-11-25)

Observed in the owner's in-game chat with deterministic routing, local LFM,
backend=relay and debug enabled. These items are open; no fixes are claimed.

- [ ] **P0 — Incorrect meaning accepted for execution.** `flaps copmbat` dispatched
  Flaps Up. Validate requested semantics against aircraft capabilities; unsupported
  states must never be coerced into the nearest supported enum. Add this exact replay
  and related unsupported-state/typo cases with intercepted executors. A well-formed
  model tool call is not evidence that its interpretation is correct.
- [ ] **P1 — Cloud fallback unavailable without a clear explanation.** Show effective
  backend, local model and cloud readiness (including missing session key) in Settings
  and compact diagnostics. Offer explicit cloud configuration; do not silently send
  chat to a provider. Verify local failure escalates when OpenRouter is configured.
  A plausible but semantically incorrect local proposal also needs a review policy;
  ordinary failure fallback alone cannot catch it.
- [ ] **P1 — State questions fall into command-error replies.** Separate live-state
  questions, aircraft knowledge/control help, action requests and conversation. Wire
  read-only fuel, loadout and flight-state tools to fresh aircraft/session observations,
  with units, timestamps and unavailable states. `whats my fuel level`, `what missiles
  do I have` and `whats the chaffe flare command` must reach the correct query/help path.
  Reuse existing telemetry infrastructure; do not fabricate state from model knowledge.
- [ ] **P1 — Excessive confirmation for ordinary commands.** Do not require confirmation
  for a clear supported action with valid permissions and execution checks. For absolute
  light on/off requests, observe state where reliable and execute only if necessary;
  when only a toggle is available, explain that limitation rather than pretending it
  implements an absolute state. Retain clarification for genuinely ambiguous meanings.
- [ ] **P1 — Cockpit transcript is visually unreadable.** Render user, assistant and
  debug as separate message types with distinct high-contrast colors and text labels.
  Keep routine assistant replies short; collapse/hide verbose diagnostics by default.
  Stop prepending the repeated permissions/checks paragraph to every assistant reply.
  Apply to both native cockpit and desktop views; validate readability in the F-15C.
- [ ] **P1 — Brittle language handling.** `navlights off` fails while `nav lights off`
  resolves; trailing punctuation and typos cause inconsistent results. Keep a small
  deterministic fast path, use catalogue-grounded interpretation for varied language,
  and test representative paraphrases instead of enumerating every possible sentence.
  Preserve negation, questions and numeric/state meaning during normalization.
- [ ] **P2 — Numeric throttle absent.** Define and implement percentage-of-axis semantics
  using the installed module axis, with strict range validation. Do not equate throttle
  position with RPM, thrust percentage or a military-power detent. Replay `throttle 70%`.
- [ ] **P1 — End-to-end acceptance over isolated pass counts.** Replay this full cockpit
  conversation across deterministic/local/cloud routes. Record interpretation, selected
  control, execution result and observed effect separately; include physical TX16S input
  coexistence. Coverage and schema validity alone do not establish cockpit usability.

Target flow: request classification -> current aircraft capabilities and read tools ->
grounded interpretation -> semantic review -> checked execution or concise answer.
Map aircraft controls and units explicitly; do not require an exhaustive phrase dictionary.

## Earlier UI priority (2026-11-24; retained context)

Build the in-flight chat interface. Touch Portal and TX16S work is deferred and is
not an acceptance dependency for chat. Preserve historical implementation evidence
below. TrackIR compatibility remains separate from mission-test prerequisites.
See [UI references and boundaries](ui-references.md)
for the research behind the native-panel-first prototype direction.

Phases are capability gates: a phase is done when its exit evidence exists, not when its
code is written. Each phase keeps the earlier phases' tests passing. Compatibility is
claimed only for the exact DCS build, aircraft, and controllers tested on real hardware.

## Architecture decision (2026-11-17)

DCS-Skunkworks DCS-BIOS is the primary runtime integration for telemetry and supported
cockpit commands. Read capabilities and field definitions from the installed version;
do not assume identical support across F-15C, P-51D, and F-14. Keep upstream files
unchanged. Python owns orchestration, controller diagnostics, and binding-file edits.

Supplementary Lua fills a documented gap only when DCS exposes the necessary API.
Lifecycle, pause/unpause, exit, and game screenshots use our separate GUI hook.
Missing export observations may need a separate export script: GUI hooks and the export
environment are distinct. Preserve existing integrations and callback chaining. No
arbitrary Lua execution and no bypass of unavailable data or server restrictions.

Start DCS-BIOS reader hardening now (#27), independently of controller discovery and
the supplementary Lua installer/protocol (#25/#26). Hardware setup remains a separate
workstream. Gate C validates the providers actually used, not a mandatory custom bridge.

## Issue index and implementation evidence

Current Joker work is coordinated by [tracker #50](https://github.com/range-et/dcs-mcp/issues/50).
The earlier infrastructure/control backlog below is retained under
[tracker #1](https://github.com/range-et/dcs-mcp/issues/1); completed code is not
equivalent to a passed hardware or mission gate.

| Workstream | Issues | Current evidence / remaining gate |
| --- | --- | --- |
| Foundations | #2–#10 | Scaffold CI, device inventory, parser spike, fault tests and acceptance protocol. Legal clearance, expanded mutation review and final backend decision remain. |
| Read-only setup | #11–#17 | WinMM list/sample, safe literal parser, override reference and native Make HTML conflict audit. Stable identity, offline defaults resolution and full audit remain. |
| Reversible setup | #18–#23 | Scalar and reference-bound table plans, surgical edits, backups and recovery tested synthetically. Native-reference conflict checks added; new-file creation, offline defaults resolution and physical acceptance remain. |
| Runtime integration | #24–#29, #38 | Lua 5.1 harness, bounded protocol, BIOS definitions/freshness, journalled hook install/restore, mission presets and timestamped events. Richer capture metadata and remaining Gate C cases stay open. |
| Aircraft actions | #30–#33 | F-15C light toggle, P-51D set/restore and F-14 8→0→8/no-op confirmed. TX16S default conflicts repaired and F-14 profile migrated; physical acceptance remains open. |
| Release/MCP | #34–#37 | Wheel/sdist builds and clean-install CI added. Release/compatibility acceptance remain; MCP #37 is active shared-interface work. |
| Touch Portal | [#39](https://github.com/range-et/dcs-mcp/issues/39) | Installed schema audited, 135 event references repaired, F-14 dimmers use BIOS state. Tablet round trip, TrackIR hotkey resolution and physical coexistence remain. |

See [hardware inventory](hardware.md), [commands](commands.md), and
[dated acceptance evidence](history/acceptance-2026-11-17.md). Historical TrackIR coexistence
claims require functional evidence; detecting a process does not establish it.
Touch Portal and TX16S acceptance items below are historical/deferred. TrackIR is
not a prerequisite for current CLI-only mission tests.

## 0. Scaffold and lifecycle exploration

Packaging, `src` layout, `dcsctl` CLI with JSON envelope and exit codes, strict boundary
models, pure core vs adapters, honest `not_implemented` errors. Pure axis diagnostics
from recorded files and read-only Saved Games discovery. pytest/coverage, Hypothesis,
Ruff, mypy `--strict`, a small mutmut target, CI on Linux and Windows. GPLv3 notices.
The experimental session command also launches an F-15C mission, uses the GUI hook for
unpause/exit/screenshots, and reads an existing DCS-BIOS install. See
[lifecycle exploration](history/lifecycle-exploration.md) for the exact live evidence.

## 1. Read-only audit

- Choose a Windows input backend after testing it against the actual controllers: axis
  resolution, hats, split throttles, duplicate devices, and stable identity across
  replug and GUID changes. `devices list` and bounded `axis sample`.
- Resolve effective F-15C bindings from installed defaults plus `Saved Games` `.diff.lua`
  overrides, per device, including modifiers and axis filters. Parse a supported subset
  of the data with a non-executing parser; refuse unsupported syntax. Never execute
  configuration Lua.
- Report competing axes and missing essentials; a duplicate is not automatically an
  error. Include TrackIR center/pause hotkeys in conflict checks.

**Exit evidence:** the audit matches DCS's Controls screen for F-15C on the owner's
machine and devices, including defaults, overrides, and modifiers. No writes.

## 2. Reversible controls edits

- Change plans as validated models; `bindings preview`, `apply`, `restore`. Writes only
  with DCS closed, only inside discovered DCS config folders and app-owned backups.
- Backup before every write, detect external edits since preview, preserve unrelated
  settings and unknown fields byte-for-byte, refuse what cannot be rewritten safely.
- A transaction journal with crash recovery for multi-file changes; per-file atomic
  replace alone is not a transaction.
- Axis tuning recommendations (deadzone, curve, saturation, inversion) kept separate
  from device calibration and from scheme design.

**Exit evidence:** changes survive a DCS restart, live input behaves as intended, and
restore returns the previous bytes.

## 3. DCS-BIOS observations and supplementary Lua

- #27: Harden the existing reader: bounded incremental framing, partial TCP reads,
  malformed frames and resynchronization, EOF/timeouts, and unavailable unobserved fields.
  Then load installed JSON definitions (addresses, masks, shifts, string lengths and
  aircraft aliases), replacing the exploration's hard-coded addresses.
- Add snapshots with source/version, units, receive times, session identity, and explicit
  unsupported/unobserved/stale states. A quiet stream alone cannot distinguish pause,
  disconnection, or restricted exports. Invalidate cached fields across session changes.
  UDP loss/reordering is not fully detectable in the native protocol; document limits.
- #24: Test our GUI hook with mocked DCS globals. #25/#26: install and define a bounded,
  versioned, allowlisted protocol for supplementary Lua only for identified gaps.
  Never modify DCS-BIOS's own files; chain an export supplement only if one is needed.
- #28/#38: game-render screenshots and configurable lifecycle through the GUI hook.
  Missing DCS-BIOS must not disable independent lifecycle or controller capabilities.

**Exit evidence:** current versus stale observations are distinguishable; coexistence
with installed export tools is tested in single-player, recording the DCS-BIOS version
and per-aircraft capabilities. Lua tests are required for any supplementary Lua used.

## 4. Aircraft-specific bounded actions

A small explicitly listed action set per aircraft (F-15C first, then the owner's other
aircraft such as P-51D and the F-14 pilot seat), each with capability detection, bounded
execution, explicit opt-in for live flight, stop/release behavior, and observable
confirmation where available. No blind retries of toggles after ambiguous failures.
Command IDs are not copied between aircraft.
Route supported commands through DCS-BIOS first. Use supplementary Lua only for a
reviewed, tested gap backed by an exposed DCS API; report everything else as unsupported.

## 5. Later

Release hardening (clean install, upgrade/uninstall, dependency and licence review,
compatibility matrix). MCP is already active scope in #37, sharing the CLI's command
and observation service rather than waiting for this historical release phase.
Document DCS-BIOS installation/version requirements and detect missing or incompatible
installations. Do not silently install, upgrade, remove, or redistribute DCS-BIOS.

## Implementation status and earlier copilot prototype

### Current acceptance blockers: catalogue-backed language interface

- [ ] Pass local-model semantic replay before another cockpit execution test. On
  2026-11-25, the installed LFM server reported `supports_tool_calls=false`.
  A constrained JSON adapter now produces tool selections, but the intercepted
  replay still selected Flaps Up for "flaps combat" and supplied an unwanted
  argument for the no-argument Landing Gear Down command. No simulator input was
  sent. Transport/schema validity alone does not establish correct interpretation.
- [ ] Verify OpenRouter escalation with a configured credential. No saved or
  environment credential was available during the replay; cloud behavior has
  mocked coverage, not live acceptance.
- [ ] Complete native autocomplete installation and live UX acceptance after DCS
  is closed. Do not interrupt the active mission to replace the hook.

The intended interface is natural language interpreted by the LLM against the
installed aircraft catalogue, with optional slash commands and prompted arguments.
Human chat and the MCP server use the same catalogue and checked executor. Do not
expand phrase dictionaries to compensate for the model failures above.

The [routing design](routing-spec.md) describes direct catalogue commands and
small-LLM interpretation with cloud escalation, sharing observations and execution.
The earlier deterministic and Needle routes have been removed. Alias caching and
training remain gated on replay evidence; mission acceptance remains outstanding.

Give the player a hideable chat panel for natural-language cockpit requests and
feedback. Prototype a small DCS-native GUI-hook panel first, using Scratchpad as the
interaction and installation reference; retain a Windows overlay as the fallback.
This is a research-based choice, not a claim of supported or stable DCS UI APIs.
Use a configurable shortcut to open and focus the text field, Enter to submit and
release typing focus, and Esc to hide the panel and release input. Passive replies
must never focus or reopen the panel. Start with local echo, then read-only chat
requests, then supported actions through the existing capability checks.

**First prototype: input coexistence.** Try opening, typing, submitting, dismissing,
and reopening the panel in a single-player flight before connecting an agent. Check
that typing in the panel triggers no DCS bindings, the shortcut avoids DCS and TrackIR
conflicts, and the active flight controls and head tracking work throughout.
No Touch Portal or TX16S setup is required. Verify that keyboard and mouse controls resume
immediately after closing, including when a key is held during the focus change.
Record the DCS build and display mode. Test hidden, passive and composing states,
mission stop/reload, backend failure and held keys across focus changes. If native
UI APIs cannot meet these gates, test a Windows overlay against the same criteria.

**Earlier copilot scenario: F-14 single-player from the pilot seat.** Use Heatblur's
Jester as the reference interaction. Verify through `dcsctl` whether the available
interfaces support identifying the currently selected simulated radar contact,
requesting a lock, and reading back the result. Then wire a request such as “Lock
the selected contact” to a bounded aircraft-specific action. Ask for clarification
if the contact is ambiguous and report a lock only when confirmed by the sim.
Use the existing live-action opt-in and capability checks. This earlier scenario
does not limit current agent authority: simulated weapon release is part of the
new upper-end mission test in [product-scope.md](product-scope.md).

## Test requirements

- **Unit and property tests** (Hypothesis) for pure logic: binding resolution, axis math,
  validators, plan idempotence, restore recovering original bytes, unrelated assignments
  unchanged, inverted and asymmetric axes. Stateful tests for preview/apply/restore.
- **Mutation testing** (mutmut, Linux) of critical deterministic modules: binding
  merge/diff, validation, axis math, transaction decisions, command safety. Report
  killed, survived, timed-out, and excluded counts separately; every survivor touching
  write authorization, rollback, conflict detection, or command safety is killed or
  documented as equivalent.
- **Fault injection** for config transactions: locked files, denied permissions, failed
  or interrupted writes, files changed after preview, partial multi-file operations,
  damaged backups, repeated restore.
- **Protocol and Lua tests** once Lua exists: a Lua harness with mocked DCS globals and
  Lua linting; malformed, oversized, duplicate, reordered, and lost messages; timeouts,
  pause/exit, session switches, callback coexistence; no unbounded work per frame.
- **Synthetic golden fixtures** only; no proprietary game assets.
- **Windows integration tests** in CI where practical (packaging, paths, Windows APIs).
- **Acceptance on the owner's Windows PC with DCS, controllers, monitor, and TrackIR**
  before any compatibility claim, recording DCS build, aircraft, and controller identity.

Pydantic models validate shape at boundaries; a valid model can still describe an unsafe
action, so semantics are tested separately.
