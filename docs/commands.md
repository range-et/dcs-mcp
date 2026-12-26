# Pre-alpha command guide

For the new chat companion, run `uv run joker2 open`. Native panel installation,
OpenRouter settings and supervised relay commands are in the [chat guide](chat.md).
The `joker2` relay commands print JSON directly; the versioned envelope below
belongs to the existing `dcsctl` commands.

Use `uv run dcsctl --help` and each subcommand's `--help` for flags. Commands accept
`--json` for the versioned output envelope. Windows and an existing user-installed
DCS-BIOS are required for live operations; pure analysis/tests work on Linux.

```text
uv run dcsctl devices list --json
uv run dcsctl devices list --backend tx16s-hid --json
uv run dcsctl bios controls --aircraft F-15C --filter LIGHT --json
uv run dcsctl telemetry snapshot --aircraft F-15C --field ALT_MSL_FT --transport tcp --seconds 4 --json
uv run dcsctl cockpit lights --aircraft F-15C --value 1 --allow-live --json
```

For the configured seven-axis TX16S, use `devices list --backend tx16s-hid`, then
`devices read --device HID_ID --json` to read all axes/buttons. Pass that same HID ID
to `axis sample`; its axis names are `x/y/z/rx/ry/rz/slider1`, with native range 0–2048.
The reader checks the exact verified descriptor and rejects different radio layouts.
It sends no output or feature reports and does not change radio/DCS configuration.
The USB path hash is not a DCS GUID and may change after reconnecting. The default
WinMM backend remains available for other controllers; its r/u/v labels are not
DirectInput RX/RY/RZ. Neither a snapshot nor enumeration proves physical full travel.

`axis sample` requires a device ID, axis, duration, phase and output path; recording
alone is not calibration. WinMM exposes at most six axes and 32 buttons. An idle sample
cannot establish full travel or the correct DCS axis mapping.

`bios controls` reads installed JSON definitions and aliases without executing Lua.
Snapshots use fresh per-call memory, per-byte receive times and explicit unsupported,
unobserved, stale and session-mismatch states. UDP loss/reordering cannot be fully
detected by native DCS-BIOS framing. A quiet stream cannot prove pause or disconnection.
Session identity comes from the supplementary hook when present; BIOS alone does not
supply an equivalent authenticated session identity.

Lighting actions require matching fresh, unpaused single-player hook status, an
allowlisted aircraft/control, and fresh BIOS observation. P-51D/F-14 use BIOS set-state;
F-15C uses one reviewed supplementary toggle. Each observation wait is at most 60s.
No automatic retries follow ambiguous results. `confirmed: false` is not success.

`dcs session --mission FILE.miz` offers `--hold` (0–600s), `--mission-timeout` (0–1800s),
`--exit-timeout` (0–300s), `--screenshots DIR` and `--no-unpause`. Timeouts other than
hold must be positive. It refuses to launch over an existing DCS process. Cleanup uses
the hook then WM_CLOSE on the owned PID, never force termination. Instead of `--mission`,
use `--preset f15c-syria`, `p51d-caucasus`, or `f14b-syria` for those installed free-flight
missions. Missing files fail explicitly; these names do not prove terrain entitlement.
JSON events include UTC timestamps and separate elapsed seconds. `bridge install`
installs only our separate GUI hook with DCS closed;
installation is journalled under `dcsctl/backups/hook-install`, using the same OS lock
and atomic-write primitives as input transactions. Uninstall restores the exact hook
bytes present before the first managed install (or removes the file if none existed).
Upgrades retain that original backup. Repeating install/uninstall is idempotent.
An interrupted operation finishes its recorded intent when either command runs again.
External edits, damaged backups/payloads, and linked paths are refused. Existing hooks
from the old prototype are treated as predecessors, so uninstall restores them rather
than guessing ownership from a comment marker. Runtime status/request evidence is retained;
no Export.lua or DCS-BIOS file is changed.

A timed-out load, failed unpause, or owned process still running produces a nonzero
session exit code and `io_error`; timestamped events are retained in error details.
Missing BIOS telemetry alone does not fail an otherwise successful lifecycle run.

`bindings inspect` and `bindings reference` list saved overrides, explicitly excluding
effective defaults. The parser accepts literal tables only; it refuses function calls,
includes, expressions and unsupported syntax. DCS helper-based defaults are unresolved.

`bindings audit-export FILE.html --json` checks exact combo conflicts in DCS's own
Controls → Make HTML export. It reports the file SHA-256, assignment count and command
hashes sharing a combo. Modifier chords are distinct from plain keys. Regenerate the
export after changing bindings; this snapshot does not establish tuning, hardware
identity, or physical operation, and does not replace the offline defaults resolver.

`bindings reference-export FILE.html [--markdown] [--json]` produces a printable
device reference grouped by the native function categories. It includes the source
SHA-256 and snapshot limitations, omits unassigned commands, and escapes Markdown
markup. Regenerate the native export after changing controls; tuning is not included.

Lighting confirmation keeps one BIOS subscription open before and after sending the
command, allowing intermediate F-14 dimmer positions. A fresh value already matching
the request succeeds without sending another command.

`bindings preview FILE` consumes ChangePlan v1: files have `relative_path`
(inside Config/Input), `sha256` of current bytes and `changes` containing a scalar
`path` and replacement `value`. Only existing scalar nodes can be replaced. Unknown
bytes and line endings are preserved. `apply` requires DCS closed, backs up first,
checks hashes and writes a journal. `restore ID` restores a known backup;
`recover` rolls back interrupted prepared/committing transactions. External changes
or damaged backups block restoration rather than silently overwrite edits. This is
the version 1 scalar format. Version 2 adds reference-bound table insertion, replacement
and removal plus binding-list/filter/conflict checks. See [binding-plans.md](history/binding-plans.md)
for both formats and the distinction between removing an override and unbinding a default.
Neither format creates new device files or supplies a complete offline defaults resolver.

Restore records a `restoring` journal before changing any target. An interrupted
multi-file restore blocks new applies until `bindings recover` finishes it. Cockpit
lighting actions hold a per-profile OS lock from observation through confirmation;
overlapping calls fail without sending another command. Telemetry control values are
unavailable until a matching aircraft identity has been observed. Session errors retain
timestamped launch and cleanup events in their error details.
