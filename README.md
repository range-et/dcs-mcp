# Joker 2

<img src="src/dcsctl/assets/joker2-card.png" alt="Joker 2 joker playing card" width="192" />

Joker 2 is a text CLI for DCS World on Windows, surfaced through the Joker chat
window. A small LLM translates natural language into installed aircraft commands;
explicit slash commands offer direct access and prompted arguments. Humans and AI
agents share command discovery, telemetry and checked execution through the chat,
terminal and MCP interfaces, built on the `dcsctl` library. DCS-BIOS is the primary
backend, with supplementary Lua for documented gaps.

The [product scope and acceptance contract](docs/product-scope.md) is authoritative
for the owner's 2026-11-25 scope update. Acceptance targets include takeoff/landing
training missions using Joker only, then a mission-level LLM entering a combat
mission, observing telemetry, making decisions and downing a simulated drone.
One unattended F-15C cold start, takeoff and two-waypoint flight has passed in live
DCS through OpenRouter and Joker. This was cold on the runway and used stepped
simulation; taxi, landing, real-time flight and combat remain unverified. See the
[flight evidence and limits](docs/mission-acceptance-2026-11-25.md).

**Status: pre-alpha.** Command catalogues, telemetry, execution adapters and chat/MCP
foundations exist, but language correctness, interface parity and complete mission
acceptance remain open. Historical controller diagnostics and reversible input edits
are a separate workstream; see the [earlier hardware evidence](docs/acceptance-2026-11-17.md)
and [command guide](docs/commands.md) for their exact limits.

**Chat MVP:** `uv run joker2 open` launches a small desktop companion with saved
histories, a supervised assistant relay and optional OpenRouter chat. A separate
DCS-native panel prototype forwards through this companion. See the
[chat setup and command guide](docs/chat.md). Catalogue-driven slash commands and
local LFM/cloud interpretation are being consolidated into the shared command service;
legacy deterministic/Needle routes remain for compatibility. MCP is active scope.
Provider settings, semantic correctness and mission acceptance still have open gates;
see the [audited feature backlog](https://github.com/range-et/dcs-mcp/issues/50).
See the [catalogue and dialogue checks](docs/catalogue-dialogue-acceptance.md) and
[chat acceptance record](docs/chat-acceptance-2026-11-24.md)
for tested input behavior and remaining limits. Expanded FC3, P-51D and F-14
pilot/RIO/Jester interfaces are described in the [aircraft command guide](docs/aircraft-commands.md).

The [mission-agent guide](docs/mission-agent.md) describes unattended mission lifecycle,
OpenRouter-directed controls, telemetry recording and independent waypoint evaluation.
Its bounded flight steps pause the simulator between model decisions; this is explicitly
stepped simulation, not a claim of real-time piloting.

## Scope

- Owner's setup: flies F-15C (FC3), P-51D, and F-14 (pilot and RIO/Jester).
  Current development focuses on the shared text command/observation interface and
  CLI-only mission tests. Controller configuration is a separate workstream;
  Touch Portal, TX16S and TrackIR are not test prerequisites.
  F-15C is the first validation target; each further
  aircraft needs its own verification.
- UI direction and the working definition of non-invasive integration are recorded in
  [the mod UI reference study](docs/ui-references.md).
- Controller work uses a separate, safe local config adapter for DCS input files and
  Windows APIs for joystick diagnostics. Lua export is not a binding-configuration API.
- [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) is the primary runtime for
  telemetry and supported cockpit commands. Independent controller and lifecycle
  capabilities do not require it. Our supplementary Lua stays separate from its files.

**Out of scope:** a general mission editor, game-binary patches, injection, memory scraping,
internal game-code changes, the TrackIR SDK, arbitrary remote Lua execution, and
executing configuration Lua. Selecting/entering missions and reproducible simulator
test fixtures are in scope, including agent-controlled simulated combat.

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

The test gate requires 100% measured Python statement and branch coverage. Schema
tests validate every Pydantic model's JSON Schema and strict companion inputs.
The existing platform/integration coverage exclusions remain; this is not flight validation.

The gated mutation campaign targets core axis, lifecycle and chat recognition logic.
mutmut 3 needs `fork()`, so it
runs on Linux (CI job `mutation`, or a container) rather than native Windows:

```text
uv run mutmut run && uv run mutmut results
```

The expanded aircraft-command adapter campaign kills 1,479 of 1,628 mutants.
All remaining mutants have individual reviews: 27 equivalents and 122 observable
diagnostic wording changes, with no timeouts. Diagnostic changes are not counted as
equivalent or killed. See the [review ledger and reproduction steps](docs/mutation-review/README.md)
and [Joker 2 acceptance record](docs/chat-acceptance-2026-11-24.md).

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

## Shared UI tokens

The pinned `design-tokens/` submodule supplies Monad colors and fonts. Initialize
it with `git submodule update --init design-tokens`. To refresh the packaged Tk
constants and the self-contained native Lua token block, run
`uv run python scripts/generate_ui_tokens.py`. Update tokens upstream rather than
adding color or font literals to widgets. Tk supports dark and light palettes;
the native panel uses the dark palette. Generated files ship in the wheel, so
installed users do not need the submodule. The upstream MIT notice is packaged
as `src/dcsctl/assets/monad-LICENSE.txt`.
