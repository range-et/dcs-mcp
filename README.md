# dcsctl

A local, CLI-first companion for DCS World on Windows: a Python library plus the
`dcsctl` command, with human-readable output and a stable JSON envelope. Controller
setup comes first; a minimal custom Lua export companion for telemetry and bounded
cockpit actions comes later. An MCP adapter is optional and much later, despite the
repository name.

**Status: pre-alpha scaffold.** Nothing here reads DCS configuration contents, talks to
controllers, installs export scripts, or writes game or controller settings. No
compatibility with any DCS build, aircraft, or controller has been verified.

## Scope

- Owner's setup: monitor with TrackIR; flies F-15C (FC3), P-51D, and F-14 (pilot seat).
  Controllers are still unknown. F-15C is the first validation target; each further
  aircraft needs its own verification.
- Controller work uses a separate, safe local config adapter for DCS input files and
  Windows APIs for joystick diagnostics. Lua export is not a binding-configuration API.
- [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) is an optional GPL-compatible
  reference, not a required runtime.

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
| `devices list`, `bindings audit` | Fail with `not_implemented` (or `unsupported_platform`) instead of guessing. |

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

## Licence and legal questions

Original code in this repository is licensed under the GNU General Public License,
version 3 or (at your option) any later version; see [LICENSE](LICENSE). Each source
file carries `SPDX-License-Identifier: GPL-3.0-or-later`.

The GPL covers only our own code. It grants no rights to DCS World, its modules, or
TrackIR, and it does not answer whether this tool is permitted under their terms. These
questions are **unresolved**:

- Whether the DCS World EULA (including its Program Utilities / New Game Materials
  terms) and module-specific terms permit this utility, generated binding profiles,
  reading installed input definitions, Export.lua integration, and later automated
  inputs, and on what conditions for public distribution. Written clarification from
  Eagle Dynamics has not been obtained.
- Whether sending screenshots to an AI provider is permitted.
- DCS-BIOS is GPLv3: copying or adapting its code requires GPL compliance; an
  independent client is a separate analysis.
- The TrackIR SDK is proprietary and is not used. TrackIR's own software is left alone.

No DCS, module, or TrackIR files are bundled. Test fixtures are synthetic. This is not
legal advice.
