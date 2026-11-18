# dcsctl

A local, CLI-first companion for DCS World on Windows: a Python library plus the
`dcsctl` command, with human-readable output and a stable JSON envelope. Controller
setup and runtime integration are separate workstreams. DCS-BIOS is the primary backend
for telemetry and supported cockpit actions, with supplementary Lua for specific gaps.
An MCP adapter is optional and much later, despite the
repository name.

**Status: pre-alpha, with partial hardware acceptance.** Controller enumeration, bounded
axis sampling, installed DCS-BIOS definitions and telemetry snapshots, a small lighting
action allowlist, and reversible scalar edits now work. Effective default-binding
resolution and a complete controls audit remain open. See the
[current acceptance evidence](docs/acceptance-2026-11-17.md) and
[command guide](docs/commands.md) for exact limits.

## Scope

- Owner's setup: monitor with TrackIR; flies F-15C (FC3), P-51D, and F-14 (pilot seat).
  Connected hardware includes a RadioMaster TX16S, with Touch Portal also in use.
  F-15C is the first validation target; each further
  aircraft needs its own verification.
- Controller work uses a separate, safe local config adapter for DCS input files and
  Windows APIs for joystick diagnostics. Lua export is not a binding-configuration API.
- [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) is the primary runtime for
  telemetry and supported cockpit commands. Independent controller and lifecycle
  capabilities do not require it. Our supplementary Lua stays separate from its files.

**Out of scope:** mission editing, game-binary patches, injection, memory scraping,
internal game-code changes, the TrackIR SDK, arbitrary remote Lua execution, and
executing configuration Lua.

## Use

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```text
uv sync
uv run dcsctl capabilities
uv run dcsctl axis analyze tests/fixtures/axis/worn_rudder.json
uv run dcsctl dcs locate --json
```

| Command | Status |
| --- | --- |
| `capabilities` | Lists every capability as `available` or `not_implemented`. |
| `axis analyze FILE` | Diagnoses range coverage, rest noise, and center offset from a recorded `AxisRecording` JSON file, and suggests a deadzone. Thresholds are provisional; mapping the suggestion onto DCS Axis Tune is unverified. |
| `dcs locate [--saved-games DIR]` | Lists `DCS` / `DCS.*` folders and their `Config/Input` profile names. Read-only; auto-discovery uses the Windows Saved Games known folder. |
| `dcs status`, `dcs session`, `bridge install\|uninstall` | Experimental Windows lifecycle flow and GUI hook; see the lifecycle notes before use. |
| `devices list`, `axis sample` | Windows WinMM enumeration and bounded sampling; identities are provisional across replug. |
| `bios controls`, `telemetry snapshot` | Installed definitions, per-field freshness and unavailable states. |
| `cockpit lights` | Explicit live opt-in; DCS-BIOS first, supplementary Lua for F-15C. |
| `bindings inspect\|reference` | Saved overrides only; explicitly not effective defaults. |
| `bindings preview\|apply\|restore\|recover` | Existing scalar edits, hashed plans, backups and crash recovery; DCS must be closed. |
| `bindings audit` | Still `not_implemented`; unresolved defaults must not be presented as a complete audit. |

With `--json`, stdout holds exactly one envelope:
`{"schema_version": 1, "command", "ok", "result", "error": {"code", "message", "details"}}`.
Exit codes: 0 ok, 2 usage (argparse, plain text on stderr), 3 invalid input,
4 not found, 5 not implemented, 6 unsupported platform, 7 I/O error.

## Layout

- `src/dcsctl/core`: pure, deterministic logic and strict Pydantic boundary models.
  Ruff bans `ctypes`, `winreg`, `subprocess`, and adapter imports here.
- `src/dcsctl/adapters`: filesystem and Windows integrations.
- `src/dcsctl/cli.py`, `src/dcsctl/output.py`: the command and its JSON envelope.

## Development checks

```text
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

Mutation testing targets `src/dcsctl/core/axis.py` only. mutmut 3 needs `fork()`, so it
runs on Linux (CI job `mutation`, or a container) rather than native Windows:

```text
uv run mutmut run && uv run mutmut results
```

Pydantic validates boundaries; it does not replace tests. See
[docs/ROADMAP.md](docs/ROADMAP.md) for the phased plan and the tests each phase must add.
Mocked and synthetic tests never establish Windows, DCS, or hardware compatibility.
The reader bounds buffering, waits for synchronization, rejects malformed frames, and
leaves unread fields unavailable. `telemetry snapshot` loads installed definitions and
reports freshness and session changes. The older session demo retains exploration
addresses; use the snapshot command for definition-based observations.

## Licence and legal questions

Original code in this repository is licensed under the GNU General Public License,
version 3 or (at your option) any later version; see [LICENSE](LICENSE). Each source
file carries `SPDX-License-Identifier: GPL-3.0-or-later`.

The GPL covers only our own code. It grants no rights to DCS World, its modules, or
TrackIR.

**Working assumption, not legal clearance:** DCS provides Lua extensibility and export
facilities, and we assume using those exposed interfaces from a user-installed,
allowlisted Lua bridge is permitted. Python orchestrates requests through that bridge;
it does not patch, inject into, reverse engineer, or scrape the DCS process. We do not
bypass DRM, multiplayer/server export restrictions, or hidden-state restrictions, and we
bundle no DCS, module, or TrackIR assets. Controller diagnostics (Windows APIs) and local
binding configuration are separate adapters, not powers of `Export.lua`. Eagle Dynamics
has not reviewed this project.

Still open: commercial or monetized redistribution and the EULA conditions that may
attach to public releases, screenshot uploads to AI providers, later automated inputs,
DCS-BIOS reuse, and the licence variant. See [docs/legal.md](docs/legal.md) and
[issue #3](https://github.com/range-et/dcs-mcp/issues/3).
This is not legal advice.
