# Joker 2

<img src="src/dcsctl/assets/joker2-card.png" alt="Joker 2 joker playing card" width="192" />

Joker 2 (`dcsctl`) is an open-source multi-sim cockpit CLI, hands-free voice virtual
RIO / Flight Engineer, and stdio MCP companion for Windows flight simulators.
**DCS World** is the primary core; **Falcon BMS 4.38** and **Nuclear Option** load
lazily as optional simulator plugins when enabled in Settings.

Humans and AI agents share the same command discovery, live telemetry, tactical
awareness, and checked execution engine through the unified Monad Dark desktop
window, native DCS chat panel, terminal, and MCP (`joker2-mcp` / `dcs-mcp`).

**Status: pre-alpha.** Read the [product scope](docs/product-scope.md) and
[build log](BUILDLOG.md) for current milestones and open limits:

- **Automated CI:** 1,442 Python unit/property/Lua tests at **100.00% statement and branch
  coverage** (11,057 statements / 3,912 branches) + **65 compiled C# plugin unit
  tests**, **519 Slate v3 nodes & 23
  deterministic flows** (including `chucks_matrix_flow` and `version_check_flow`), **74 Chuck's Guide
  workflows**, **180-case Chuck's Guide subsystem matrix** across all **27
  `(sim, aircraft)` profiles & 18 subsystems** (180/180 verified against live
  installed DCS/BMS/Nuclear Option catalogs), **17 DCS tactical situations / 37
  multi-sim archetypes** (including `tgp_lgb_strike` with F-14B `{F14-LANTIRN-TP}`
  + `{BRU-32 GBU-12}`, Litening, ATFLIR, and Su-25T Shkval/Mercury), 300-cell
  multi-sim coverage grid (246 applicable, 54 pruned, 196 canonical live), Ruff,
  dual-platform strict Mypy (`150/150`), isolated wheel smoke, 0-warning Release C#
  plugin build, whole-repo adversarial audits (0 CRITICAL/HIGH/MEDIUM), and
  **49/49 mutants killed** across all 4 campaigns.
- **Live simulator evidence:** **33/33** live DCS World Chuck's Guide subsystem
  voice trials passed across `F-14B` LANTIRN (`10/10`: `RIO LANTIRN Power`,
  `Laser Arm`, Jester `10035` narrow `0.66` & `10014` designate `1.0`,
  `Wing Sweep Bomb Mode`, native PDCP `Display mode air to ground [LShift+4]`,
  `Master Arm`, `0.00 s` single-`pickle` refusal, `pickle, pickle` →
  `Store Release [RAlt+Space]`), `F-16C_50` Litening/HTS (`6/6`: `RIGHT HDPT`,
  `LASER ARM`, `ICP A-G`, `WPN REL`, `LEFT HDPT`, `AP ALT HOLD`), `FA-18C_hornet`
  ATFLIR/Harpoon/ATC (`7/7`: `FLIR Switch - ON`, `LTD/R - ARM`, `Master Mode A/G`,
  `Weapon Release` on `pickle`/`bruiser`, `Probe EXTEND`, `ATC Engage/Disengage`),
  `Su-25T` Shkval/SEAD (`6/6`: `(7) A-G`, `Electro-Optical`, `Laser Ranger`,
  `Target Lock` allowed, `"lock that bandit"` refused, `magnum, magnum` →
  `Weapon Fire`), and `A-4E-C` Shrike SEAD (`4/4`: `Master Armament`,
  `Flap Handle - DOWN`, `"lock him up"` refused, `pickle, pickle` →
  `Bomb Release Button [LAlt+Space]`); **16/16** live DCS World Repeat-Call Guard
  voice trials passed across `F-16C_50` (`7/7`), `FA-18C_hornet` (`5/5`), and
  `F-15C` (`4/4`) (0.00 s refusal on single `eject`/`fox 2`/`fox 3`/`jettison tanks`;
  local LFM bailout on `eject, eject, eject`; real weapon selection + release on
  `fox 2, fox 2` / `fox 3, fox 3` and `jettison tanks, jettison tanks` with zero
  Ask/Confirm modal friction and zero `Fire Warning/Extinguisher` misfires);
  **32/32** expanded live DCS tactical missions passed across all **16 tactical
  situations**; **300/300** fresh multi-sim coverage grid cells passed or verified
  pruned under Option B Hybrid (**228/228** live DCS World cells across all **23
  installed DCS aircraft** and 141 hot-loaded missions, **11/11** live Falcon BMS
  4.38 cells over `FalconSharedMemoryArea` / 486 bindings, **7/7** live Nuclear
  Option 0.35.4 cells with 16/16 BepInEx plugins / 0 Joker errors, and **54/54**
  pruned cells verified) plus **7/7** Nuclear Option & **8/8** Falcon BMS live
  voice stress trials; **6/6** live DCS carrier catapult/ski-jump launches
  (`FA-18C_hornet`, `F-14B`, `F-14A-135-GR`, `F-14BU`, `A-4E-C` via voice
  `Pilot Salute`/`Catapult Salute` on CVN-74 Stennis; `Su-33` via Kuznetsov
  ski-jump with verified `gear=0.0`) plus **4/4** cold-deck moving-carrier relative
  telemetry trials (`flight.carrier.*` at 25 kt deck speed); earlier **100/100**
  segregated DCS micro-mission corpus verified; one unattended F-15C cold start,
  takeoff, and two-waypoint stepped-simulation run passed
  ([evidence and limits](docs/mission-acceptance-2026-11-25.md)).
- **Explicitly open:** Active 3D in-flight combat dispense in BMS and Nuclear Option
  (grid runs used live sim processes + real bindings with spy key capture), full DCS
  autonomous deck/airfield taxi & landing (#64), combat drone kill (#65), and
  local-only 1.17B complex-turn parity (#52).

## Key Features

- **Modular multi-sim architecture (`src/dcsctl/sims/`):** DCS World core plus
  lazy-loaded optional plugins for Falcon BMS 4.38 (Win32 shared memory + `.key`
  parser + hardware scancode `SendInput`) and Nuclear Option (Rewired XML bindings +
  read-only single-player BepInEx 5 telemetry exporter).
- **Aviation-native Repeat-Call Safety Guard (`Guard: Repeat` ↔ `Guard: Eager`):**
  Zero modal Ask/Confirm friction. Bailout executes immediately on a **3× repeat**
  (`"eject, eject, eject"`, sending 3 rapid `LoSetCommand(83)` pulses in DCS); live
  weapon release (`"fox 1, fox 1"`, `"fox 2, fox 2"`, `"fox 3, fox 3"`,
  `"rifle, rifle"`, `"magnum, magnum"`, `"bruiser, bruiser"`, `"pickle, pickle"`,
  `"guns, guns"`) and destructive cockpit systems (`"jettison, jettison"`,
  `"fire ext, fire ext"`, `"cut engine, cut engine"`) execute immediately on a
  **2× repeat**. Single unrepeated calls are refused in `0.00 s` with the exact
  repeat phrase; arming/selecting/locking remains 1-call instant; cross-category
  mismatches (e.g. `Fire Warning/Extinguisher` on `"fox 2, fox 2"`) are always
  hard-blocked and pre-filtered even in `Guard: Eager` mode across DCS, MCP, BMS,
  and Nuclear Option.
- **Shared Auto-CMS Combat Brain & Flight Engineer:** Opt-in sub-millisecond
  countermeasure dispensing and Jester-style break/notch callouts across all aircraft;
  one-phrase power modes (`"combat power"`, `"climb power"`, `"cruise"`,
  `"max continuous"`, `"radiators auto"`, `"approach"`, `"idle"`, `/power <mode>`)
  and modular Flight Engineer assist (`/assist engine on|off`, active for DCS/BMS and
  automatically skipped for Nuclear Option).
- **Live energy telemetry & BFM advice:** Reads live IAS, AGL, AoA (deg), G-load,
  Mach, RPM, fuel %, stores, snares, and tactical picture so Joker answers dogfight
  power/energy questions directly without flipping switches on a question.
- **74 Chuck's Guide workflows, 180-case subsystem matrix & 3D switch highlight:**
  Capability-filtered workflows across all 23 DCS aircraft (including F-14A/B/BU
  LANTIRN, F-16C Litening/HTS, F/A-18C ATFLIR/HARM/Harpoon, Su-25T Shkval/SEAD,
  F-5E AN/APQ-159 WVR, and defensive/nav/emergency procedures; no A/A radar lock on
  warbirds/attack jets while permitting Su-25T/A-10A A/G target locks), holistic
  momentary-button & directional pre-filtering, and `a_cockpit_highlight` 3D switch
  boxing across clickable cockpits (including `F-14BU`).
- **Offline voice, female neural TTS & Option B hybrid router:** Optional
  Faster-Whisper CPU STT (push-to-talk or hands-free `"Joker"` wake word),
  Kokoro-82M neural TTS with Windows SAPI fallback and spoken aviation unit
  expansion (`nm` → `nautical miles`, `kt` → `knots`, `ft` → `feet`), and the
  zero-latency `route_turn_flow` complexity gate sending simple imperatives to a
  slimmed 2-tool local `LFM2.5-1.2B` prompt while routing complex/tactical turns
  straight to OpenRouter Cloud with clean escalation.
- **Portable `.env` configuration & spend tracking:** Machine-specific paths live in
  gitignored `.env` (see [`.env.example`](.env.example)) with automatic Saved Games,
  Windows Registry (BMS), and Steam `libraryfolders.vdf` (Nuclear Option) discovery.
  SQLite usage telemetry tracks local LFM vs OpenRouter calls, tokens, and USD spend
  in Settings and `/debrief`.

## Quickstart

You need Windows, DCS World, [uv](https://docs.astral.sh/uv/), Python 3.12+ with Tk,
and [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) installed in your Saved
Games DCS profile. A language model is optional for slash commands and needed for
natural language: an [OpenRouter](https://openrouter.ai/) key, a local LFM server, or
both.

1. Install the project (add optional voice and neural TTS extras if desired):

   ```powershell
   uv sync
   # Optional offline Faster-Whisper STT and Kokoro-82M female TTS:
   uv sync --extra voice --extra tts-kokoro
   ```

2. Optionally copy `.env.example` to `.env` for non-standard install paths or API
   keys (`.env` is gitignored):

   ```powershell
   Copy-Item .env.example .env
   ```

   You can also save your `OPENROUTER_API_KEY` inside Joker 2's Settings dialog.

3. With DCS closed, start Joker:

   ```powershell
   uv run joker2 up
   ```

   It checks your Saved Games DCS profile, DCS-BIOS, language model readiness,
   cockpit permissions, and (in `prod`) checks for newer Joker 2 releases against
   `https://range-et.github.io/joker_2/version.json`; installs or updates the Joker
   bridge and in-game chat panel hooks; starts local LFM if selected; and opens the
   unified Monad Dark companion window. Pass `--dcs-dir PATH`, `--profile prod|dev`,
   `--check`, or `--skip-update-check` (or run `uv run joker2 version-check [--json] [--strict]`
   directly).

4. In Settings, tick **Enable cockpit commands (single-player)** to allow Joker to
   operate cockpit controls, optionally enable **Auto countermeasures**,
   **Flight Engineer assist**, or additional simulator plugins (**Falcon BMS**,
   **Nuclear Option**), and choose **Repeat** (`Guard: Repeat`, default) or
   **Eager** (`Guard: Eager`) safety guard mode.

5. Start a single-player mission in DCS and press **Ctrl+Alt+J** for the in-game
   panel (or speak `"Hey Joker, ..."` with Wake mode enabled). Try `/commands`,
   `/workflows`, `/power combat`, `/assist engine on`, `/awacs picture`, or natural
   requests like `"dogfight mode and lock him up"`, `"combat power"`, or
   `"how do I squeeze more power out in this turn?"`.

**MCP clients:** `joker2-mcp` (also aliased as `dcs-mcp`) exposes the same catalogue, telemetry, workflow, assist,
power-mode, and checked execution tools over stdio:

```json
{
  "mcpServers": {
    "joker": {
      "command": "uv",
      "args": ["run", "--directory", "C:/path/to/joker_2", "joker2-mcp",
               "--dcs-dir", "C:/Users/you/Saved Games/DCS"]
    }
  }
}
```

**Mission agent:** `uv run joker2 mission run --instructions FILE --model MODEL
--output run.jsonl` lets an OpenRouter model launch a mission, observe telemetry, and
fly via Joker's tools. See the [mission-agent guide](docs/mission-agent.md).

## Local LFM vs OpenRouter Spend (Option B Hybrid Router)

Joker 2's Option B router (`core/routing_gate.py` + `route_turn_flow`) applies a
zero-latency deterministic complexity gate before calling any LLM: short single-action
imperatives and one-phrase power presets run locally on `LFM2.5-1.2B` with a slimmed
~160-token prompt and 2 tools (`execute_command`+`escalate` or `set_power_mode`+`escalate`),
while questions, compounds, tactical advice, ops requests, and non-radar safety checks
route directly to OpenRouter Cloud (and local escalations reset turn history cleanly).

In a clean single-pass 12-case head-to-head benchmark (`scripts/benchmark_lfm_vs_cloud.py`,
since expanded to 16 cases with repeat-call safety probes)
covering simple controls, compound chains, one-phrase power presets, non-radar safety,
BFM advice, and destructive eject:

| Mode | Model | Pass rate | Avg latency | Calls (Local / Cloud) | Benchmark cost | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| Local only | `LFM2.5-1.2B-Instruct` Q4_K_M (`127.0.0.1:8001`) | 9 / 12 (75.0%) | 0.20 s | 19 / 0 | $0.0000 | Up from 4/12 (33.3%) before Option B prompt/2-tool slimming. |
| **Option B Hybrid** | **Gate → Slimmed LFM → Clean Cloud** | **12 / 12 (100.0%)** | **1.13 s** | **7 / 9** | **$0.0032** | Up from 4/12; 6/12 handled locally in 0.09–0.25 s ($0.00). **37.6% faster, 40% fewer cloud calls, 46.8% cheaper** than Cloud-only. |
| Cloud only | `openai/gpt-4.1-mini` via OpenRouter | 12 / 12 (100.0%) | 1.81 s | 0 / 15 | $0.0060 | Baseline frontier cloud routing across all 12 prompts. |

Cumulative OpenRouter spend across all Slate Qwen forging, the 100/100 live DCS
corpus, the full **300/300 live multi-sim coverage grid** (515 voice prompts across
23 DCS aircraft + BMS + Nuclear Option: **$0.46** in `dev`), Option B forging, and
benchmarks totaled **~$1.76**. Option B Hybrid (Local LFM + OpenRouter) is recommended
when running local LFM alongside OpenRouter; Settings and `/debrief` display running
call/token/USD totals.

## Documentation

- [Build & verification guide](BUILD.md) and [Build Log](BUILDLOG.md)
- [Multi-sim architecture](docs/multi-sim-architecture.md) and [Product scope](docs/product-scope.md)
- [Chat window, native panel, routing and providers](docs/chat.md)
- [Aircraft command guide](docs/aircraft-commands.md) and [Workflows](docs/workflows.md)
- [Mission agent](docs/mission-agent.md) and [Routing spec](docs/routing-spec.md)
- [Roadmap](docs/ROADMAP.md), [Security review](docs/security-review.md), and [Historical records](docs/history/README.md)

## Architecture & Layout

- `src/dcsctl/core`: pure deterministic logic and strict Pydantic boundary models
  (Ruff forbids `ctypes`, `winreg`, `subprocess`, and adapter imports here).
- `src/dcsctl/adapters`: DCS runtime, DCS-BIOS mirror, chat UI, voice/TTS, Flight
  Engineer, Auto-CMS, MCP server, and Windows integrations.
- `src/dcsctl/sims`: lazy-loaded optional simulator plugins (`bms.py`,
  `nuclear_option.py`, shared `_win32_input.py`).
- `src/dcsctl/lua`: supplementary DCS Lua bridge (`dcsctl-hook.lua`) and native
  in-game chat panel.
- `plugins/nuclear-option-telemetry`: optional C# BepInEx 5 single-player telemetry
  exporter for Nuclear Option.
- `slate/`: Slate v3 nodes (519) and deterministic flows (23) compiling all
  Slate-managed modules under `src/dcsctl/`. Edit nodes and forge via Slate rather
  than hand-editing compiled outputs (see [AGENTS.md](AGENTS.md)).
- `site/`: Monad System static GitHub Pages documentation (`scripts/build.py pages`).

## Build & Verification

One unified CLI (`scripts/build.py`, also wrapped by `Makefile`) runs every gate:

```powershell
# Default verification (tokens, Slate CI, Ruff, strict Mypy, 100%-cov pytest, Pages; also `make check`):
uv run python scripts/build.py

# Full release gate (adds wheel smoke, all 4 mutation campaigns, C# plugin build; also `make all`):
uv run python scripts/build.py all

# Check Joker 2 and Monad System versions against GitHub Pages manifests:
uv run python scripts/build.py version-check

# Preview GitHub Pages locally:
uv run python scripts/build.py pages-serve --port 8000
```

See [BUILD.md](BUILD.md) for one-time `slate-tool` / `design-tokens` submodule setup
and optional C# BepInEx plugin build instructions. Mocked and unit tests never
establish live flight acceptance.

## Controller Tools (`dcsctl`)

`dcsctl` also includes read-only discovery, bridge lifecycle, telemetry inspection,
and controller/axis diagnostics from the controller workstream (see
[docs/commands.md](docs/commands.md)):

```powershell
uv run dcsctl capabilities
uv run dcsctl dcs locate --json
uv run dcsctl axis analyze tests/fixtures/axis/worn_rudder.json
```

## Licence, Legal & Attribution

Original code in this repository is licensed under the GNU General Public License,
version 3 or (at your option) any later version; see [LICENSE](LICENSE). Each source
file carries `SPDX-License-Identifier: GPL-3.0-or-later`.

The GPL covers only this repository's code and grants no rights to DCS World, Falcon
BMS, Nuclear Option, or TrackIR. Joker uses exposed user-installed Lua/shared-memory
/BepInEx export interfaces without patching binaries, injecting code, bypassing DRM,
or enabling multiplayer automation. Independent open-source project; not affiliated
with Eagle Dynamics, Benchmark Sims, or Shockfront Studios. See
[docs/legal.md](docs/legal.md) and [issue #3](https://github.com/range-et/joker_2/issues/3).

Visual tokens and web styling come verbatim from the pinned
[Monad System](https://github.com/range-et/monad_system) (`design-tokens/`, MIT
license packaged as `src/dcsctl/assets/monad-LICENSE.txt`).
