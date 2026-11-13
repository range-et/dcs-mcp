# Roadmap

Phases are capability gates: a phase is done when its exit evidence exists, not when its
code is written. Each phase keeps the earlier phases' tests passing. Compatibility is
claimed only for the exact DCS build, aircraft, and controllers tested on real hardware.

## 0. Scaffold (current)

Packaging, `src` layout, `dcsctl` CLI with JSON envelope and exit codes, strict boundary
models, pure core vs adapters, honest `not_implemented` errors. Pure axis diagnostics
from recorded files and read-only Saved Games discovery. pytest/coverage, Hypothesis,
Ruff, mypy `--strict`, a small mutmut target, CI on Linux and Windows. GPLv3 notices.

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

## 3. Custom Lua observations

A minimal GPLv3 Lua export companion with a versioned, allowlisted, size-bounded protocol
to the CLI. It chains existing `Export.lua` integrations instead of replacing them and
supports clean uninstall. Ownship telemetry with timestamps, units, session identity,
freshness, and explicit unsupported fields. DCS window screenshots with capture metadata.
Multiplayer export restrictions are respected as capability limits.

**Exit evidence:** current versus stale observations are distinguishable; coexistence
with installed export tools is tested in single-player.

## 4. Aircraft-specific bounded actions

A small explicitly listed action set per aircraft (F-15C first, then the owner's other
aircraft such as P-51D and the F-14 pilot seat), each with capability detection, bounded
execution, explicit opt-in for live flight, stop/release behavior, and observable
confirmation where available. No blind retries of toggles after ambiguous failures.
Command IDs are not copied between aircraft.

## 5. Later

Release hardening (clean install, upgrade/uninstall, dependency and licence review,
compatibility matrix) and, only if a client needs it, a thin MCP adapter over the CLI.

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
