# Joker 2

<img src="src/dcsctl/assets/joker2-card.png" alt="Joker 2 joker playing card" width="192" />

Joker 2 is a text CLI for DCS World on Windows, surfaced through the Joker chat
window. A small LLM translates natural language into installed aircraft commands;
explicit slash commands offer direct access and prompted arguments. Humans and AI
agents share command discovery, telemetry and checked execution through the chat,
terminal and MCP interfaces, built on the `dcsctl` library. DCS-BIOS is the primary
backend, with supplementary Lua for documented gaps.

**Status: pre-alpha.** Read the [product scope](docs/product-scope.md) for what Joker
is meant to do and how it is accepted. Command catalogues, telemetry, cockpit
operations, chat, MCP and the mission agent work. On 2026-12-25 a live smoke run
launched each of the owner's 19 installed aircraft and checked identity, telemetry,
the command catalogue, workflows and DCS-BIOS; that is not flight acceptance. One
unattended F-15C cold start, takeoff and two-waypoint flight has passed in stepped
simulation ([evidence and limits](docs/mission-acceptance-2026-11-25.md)). Taxi,
landing, real-time flight and combat remain unverified, and language correctness is
still tracked in the [feature backlog](https://github.com/range-et/dcs-mcp/issues/50).

## Quickstart

You need Windows, DCS World, [uv](https://docs.astral.sh/uv/), Python 3.12+ with Tk,
and [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) installed in your Saved
Games DCS profile. A language model is optional for slash commands and needed for
natural language: an [OpenRouter](https://openrouter.ai/) key, the local LFM model,
or both.

1. Install the project from this checkout:

   ```powershell
   uv sync
   ```

2. Optionally set `OPENROUTER_API_KEY` for natural language; you can also save a key
   in Settings later. For the local model, install the llama.cpp server and the LFM
   model file first ([setup](docs/chat.md#running-lfm-locally)).

3. With DCS closed, start Joker:

   ```powershell
   uv run joker2 up
   ```

   It checks your Saved Games DCS profile, DCS-BIOS, the language model setup and
   cockpit command permission, installs or updates the Joker bridge and in-game chat
   panel hooks, starts the local model when you chose it, then opens the companion
   window. Keep the window running; it relays the in-game panel. Pass
   `--dcs-dir PATH` for a profile outside `Saved Games\DCS`, or `--check` to report
   without changing anything.

4. In Settings, tick **Enable cockpit commands (single-player)** if you want Joker to
   operate the aircraft, and choose local interpreter `lfm` if you installed it. The
   next `joker2 up` starts the local model for you.

5. Start a single-player mission in DCS and press **Ctrl+Alt+J** to open the in-game
   panel. Try `/commands`, `/gear` to list the gear options, a question such as
   `what's my fuel?`, `/awacs picture`, or `/coach cold_start`. In FC3 aircraft such
   as the F-15C, Joker refuses gear retraction below 5 m above the ground. Slash
   commands run as soon as you send them; when the assistant acts on a
   natural-language request, destructive controls ask you to `/confirm` first.

**Voice (optional):** run `uv sync --extra voice`, then hold the window's Mic button
or the push-to-talk key (F8 by default) to speak. For hands-free use, set **Voice mode**
to *Wake word 'Joker'* in Settings and start each request with "Joker", as in
"Joker, what's my fuel?". Saying just "Joker" gives you 6 seconds for the command.
Speech runs offline on the CPU; the window's status line shows phrases it heard
without the wake word. The window's TTS button reads replies aloud.

**MCP clients:** `dcs-mcp` is a stdio MCP server with the same catalogue, observation
and checked command tools. For example, in a client's MCP configuration:

```json
{
  "mcpServers": {
    "joker": {
      "command": "uv",
      "args": ["run", "--directory", "C:/path/to/dcs-mcp", "dcs-mcp",
               "--dcs-dir", "C:/Users/you/Saved Games/DCS"]
    }
  }
}
```

**Mission agent:** `uv run joker2 mission run --instructions FILE --model MODEL
--output run.jsonl` lets an OpenRouter model start a mission, observe telemetry and fly
through Joker's tools. See the [mission-agent guide](docs/mission-agent.md).

## Documentation

- [Chat window, native panel, routing and providers](docs/chat.md)
- [Aircraft command guide](docs/aircraft-commands.md) and [workflows](docs/workflows.md)
- [Mission agent](docs/mission-agent.md) and [routing design](docs/routing-spec.md)
- [Roadmap](docs/ROADMAP.md) and [security review](docs/security-review.md)
- [Historical records](docs/history/README.md)

## Scope

- Owner's setup: flies F-15C (FC3), P-51D, and F-14 (pilot and RIO/Jester).
  Current development focuses on the shared text command/observation interface and
  CLI-only mission tests. Controller configuration is a separate workstream;
  Touch Portal, TX16S and TrackIR are not test prerequisites.
  F-15C is the first validation target; each further
  aircraft needs its own verification.
- UI direction and the working definition of non-invasive integration are recorded in
  [the mod UI reference study](docs/ui-references.md).
- [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) is the primary runtime for
  telemetry and supported cockpit commands. Our supplementary Lua stays separate from
  its files.

**Out of scope:** a general mission editor, game-binary patches, injection, memory scraping,
internal game-code changes, the TrackIR SDK, arbitrary remote Lua execution, and
executing configuration Lua. Selecting/entering missions and reproducible simulator
test fixtures are in scope, including agent-controlled simulated combat.

## Controller tools

The `dcsctl` command holds discovery, bridge, telemetry and controller-setup tools
from the separate controller workstream. See the [command guide](docs/commands.md)
for their exact limits.

```text
uv run dcsctl capabilities
uv run dcsctl dcs locate --json
uv run dcsctl axis analyze tests/fixtures/axis/worn_rudder.json
```

| Command | Status |
| --- | --- |
| `capabilities` | Lists every capability as `available` or `not_implemented`. |
| `axis analyze FILE` | Diagnoses range coverage, rest noise, and center offset from a recorded `AxisRecording` JSON file, and suggests a deadzone. Thresholds are provisional; mapping the suggestion onto DCS Axis Tune is unverified. |
| `dcs locate [--saved-games DIR]` | Lists `DCS` / `DCS.*` folders and their `Config/Input` profile names. Read-only; auto-discovery uses the Windows Saved Games known folder. |
| `dcs status`, `dcs session`, `bridge install\|uninstall` | Experimental Windows lifecycle flow and GUI hook. |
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
- `src/dcsctl/adapters`: DCS runtime, chat, MCP, mission and Windows integrations.
- `src/dcsctl/lua`: the supplementary DCS hook and native chat panel.
- `slate/`: the Slate nodes and flows that most modules above are compiled from.
  Edit the nodes, not the compiled files (see [AGENTS.md](AGENTS.md)).

## Development checks

The Slate checks need the `slate-tool` submodule, Node.js 22 and a compiled Slate
extension, and the verifier runs Slate checks in the project's Python environment.
Set them up once:

```text
uv sync
git submodule update --init
npm ci --prefix slate-tool --ignore-scripts
npm ci --prefix slate-tool/vscode-extension
npx --prefix slate-tool/vscode-extension tsc -p slate-tool/vscode-extension
```

Then run:

```text
node slate-tool/scripts/compile-slate.js . src
node slate-tool/vscode-extension/out/cli/slate_verify_ci.js --workspace .
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

CI also fails when the compiled modules drift from their Slate nodes. The test gate
requires 100% measured Python statement and branch coverage. Schema tests validate
every Pydantic model's JSON Schema and strict companion inputs. Mocked and synthetic
tests never establish Windows, DCS, or hardware compatibility.

The gated mutation campaign targets the core axis, lifecycle, chat and HUD banner
logic. mutmut 3 needs `fork()`, so it runs on Linux (CI job `mutation`, or a
container) rather than native Windows:

```text
uv run mutmut run && uv run mutmut results
```

`scripts/check_natural_mutations.py` runs the focused language, mission and review
campaigns on any platform. Earlier campaign ledgers are in
[docs/mutation-review](docs/mutation-review/README.md).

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
