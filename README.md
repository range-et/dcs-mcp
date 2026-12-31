<p align="center">
  <img src="src/dcsctl/assets/joker2-card.png" alt="Joker 2" width="192" />
</p>

<h1 align="center">Joker 2</h1>

<p align="center">
  Voice, chat, and CLI co-pilot for DCS World (with optional Falcon BMS and Nuclear Option support).<br />
  Version <code>0.0.1</code> — Release Candidate <code>v0.0.1-rc.1</code> (pre-alpha).
</p>

---

## What It Is

Joker 2 (internal package name `dcsctl`) is a Windows desktop companion and text CLI for flight simulators, built primarily for **DCS World** single-player.

You can talk to it, type commands into its desktop or in-game chat window, bind a HOTAS button to it, or drive it over MCP. It reads live telemetry from your cockpit and translates requests into real installed aircraft controls, checklists, and tactical callouts.

What it is **not**:
- It does not patch game binaries, inject code into simulator memory, or work in multiplayer (cockpit automation is blocked in multiplayer and while paused).
- It is still pre-alpha (`v0.0.1` / `v0.0.1-rc.1`): basic voice/chat cockpit control, radar targeting, checklists, and defensive assists work in single-player DCS; autonomous taxi/landing and broader combat autonomy are still open work (see [docs/product-scope.md](docs/product-scope.md)).

## How It Works

Joker 2 splits simulator integration cleanly from decision logic:

1. **DCS World bridge (read-only export + standard inputs):**
   - `joker2 up` installs two Lua scripts into `<Saved Games>\DCS\Scripts\Hooks\`:
     - `dcsctl-hook.lua` writes live aircraft telemetry (`status.txt`), HUD/MFD indicator readouts (`indicators.txt`), and mission contacts (`tactical.tsv`), and executes standard DCS cockpit inputs (`LoSetCommand` / `device:SetCommand`) one bounded request at a time.
     - `dcsctl-chat-hook.lua` provides the optional in-game chat and HUD banner overlay (`Ctrl+Alt+J`).
   - [DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios) supplies clickable switch states and cockpit warning/RWR lamps over local TCP.
2. **Python companion (`src/dcsctl/`):**
   - Discovers your active aircraft and its installed DCS control catalog (plus physical keyboard/HOTAS bindings).
   - Routes natural-language requests through an LLM (OpenRouter cloud model, optional local LFM server, or no LLM at all if you only use `/slash` commands and HOTAS assists) into typed cockpit tools.
   - Runs optional co-pilot assists (`src/dcsctl/assists/`):
     - **Smart Radar Lock:** Triggered by voice (`"lock that guy"`, `"lock them all up"`, `"next bandit"`, `"drop lock"`) or directly by a dedicated HOTAS button polled from Windows. Uses your helmet gaze, live radar state, and stores to pick a target/weapon/mode and send normal aircraft HOTAS/MFD presses.
     - **Smart Radio & ATC Comms (`auto_radio.py`):** Reads live cockpit radio frequencies and mission stations (carrier, airfield, AWACS, tanker), tunes COMM1/COMM2 directly when Realistic Comms requires it, keys the aircraft's radio-specific PTT, and reads back ATC/Marshal replies.
     - **Auto-CMS:** Opt-in background loop (5 Hz) that watches RWR lock and missile-launch telemetry, dispenses chaff/flares with cooldowns, and calls out break/notch directions.
     - **Flight Engineer & Power Modes:** One-phrase power presets (`"combat power"`, `"climb"`, `"cruise"`, `"approach"`, `"radiators auto"`) plus optional background alerts for warbird overheating, high AoA/low speed, and bingo fuel.
     - **Winchester Weapon Switch:** Automatically selects the next onboard air-to-air missile (or gun) when the current weapon type runs out.
     - **Guided Checklists / Teaching Mode:** Runs multi-step procedures automatically, or (when Teaching Mode is on) highlights one 3D switch at a time in the cockpit and waits for you to flip it.
3. **Repeat-call safety guard:**
   - Normal switches run immediately.
   - Destructive or live-weapon actions require a spoken/typed repeat instead of a confirmation popup: **3×** for bailout (`"eject, eject, eject"`), **2×** for weapons release (`"fox 1/2/3, fox 1/2/3"`, `"pickle, pickle"`, `"guns, guns"`) and jettison/engine cutoff (`"jettison, jettison"`, `"cut engine, cut engine"`). Can be relaxed in Settings (`Guard: Repeat` vs `Guard: Eager`).
4. **Optional simulators (`src/dcsctl/sims/`):**
   - **Falcon BMS 4.38** (Win32 shared memory + `.key` bindings + `SendInput`) and **Nuclear Option** (Rewired XML bindings + optional read-only single-player BepInEx 5 telemetry DLL in `plugins/nuclear-option-telemetry/`) stay disabled and unloaded unless you enable them in Settings.

## Requirements

- **Windows** with **DCS World**
- **Python 3.12+** (with Tk) and **[uv](https://docs.astral.sh/uv/)**
- **[DCS-BIOS](https://github.com/DCS-Skunkworks/dcs-bios)** installed in your Saved Games DCS folder (recommended for full clickable cockpit readback)
- An **[OpenRouter](https://openrouter.ai/)** API key (or a local LFM server) if you want natural-language voice/chat routing; `/slash` commands and HOTAS Smart Lock work without an LLM

## Installation

```powershell
uv sync
```

Install optional local voice / TTS extras if you want hands-free speech:

```powershell
# Offline speech-to-text (Faster-Whisper) and/or Sherpa-ONNX:
uv sync --extra voice
# Optional neural female TTS (falls back to Windows SAPI if omitted):
uv sync --extra tts-kokoro
```

If your simulator folders live in non-default locations, copy `.env.example` to `.env` (gitignored) and set `DCS_INSTALL_DIR`, `FALCON_BMS_DIR`, `NUCLEAR_OPTION_DIR`, or `OPENROUTER_API_KEY`:

```powershell
Copy-Item .env.example .env
```

You can also enter and save your OpenRouter API key directly inside Joker 2's Settings dialog.

## How to Use

1. **Start Joker (with DCS closed the first time so hooks install cleanly):**

   ```powershell
   uv run joker2 up
   ```

   This locates your Saved Games DCS profile, installs or updates `dcsctl-hook.lua` and `dcsctl-chat-hook.lua`, checks readiness, and opens the Joker 2 desktop window.
   Useful flags: `--dcs-dir PATH`, `--profile prod|dev`, `--check`, `--skip-update-check`.

2. **Configure Settings:**
   - Check **Enable cockpit commands (single-player)** so Joker is allowed to actuate controls.
   - Pick your OpenRouter model and API key (if using natural language).
   - Pick your **Voice mode**: `ptt` (default key `F8` or a `Joy0:BtnX` HOTAS button) or `wake` (hands-free `"Hey Joker, ..."`).
   - Optionally enable **Auto countermeasures**, **Flight Engineer assist**, **Teaching mode**, or **Falcon BMS / Nuclear Option** plugins.
   - Optionally bind **Smart Lock + Missile HOTAS** and **Drop Radar Lock HOTAS** (leave those buttons unbound inside DCS Controls so DCS does not trigger a duplicate input).

3. **Fly a single-player mission in DCS:**
   - Press **Ctrl+Alt+J** for the in-game overlay panel, use the desktop window, or talk via PTT / wake word.
   - Try direct slash commands:
     - `/commands` — list/search controls for your current aircraft
     - `/workflows` and `/workflow <topic>` — view aircraft procedures with your actual keybinds
     - `/bindings <query>` — look up your keyboard/HOTAS bindings
     - `/power <combat|climb|cruise|approach|radiators auto|idle>` — apply a power preset
     - `/assist cms on|off` and `/assist engine on|off` — toggle background assists
     - `/awacs picture` or `/picture` — tactical picture / divert info
     - `/where <switch>` — highlight a 3D switch inside clickable cockpits
   - Or use natural language:
     - `"gear up"`, `"flaps half"`, `"master arm on"`, `"select sparrows"`
     - `"lock that guy"`, `"lock them all up"`, `"next bandit"`, `"drop lock"`
     - `"combat power"`, `"what's my fuel and stores?"`, `"vector to carrier"`
     - `"fox 2, fox 2"`, `"eject, eject, eject"`

### MCP Server and CLI

External AI clients can connect to the same command and telemetry surface over stdio MCP (`joker2-mcp`):

```json
{
  "mcpServers": {
    "joker": {
      "command": "uv",
      "args": [
        "run", "--directory", "C:/path/to/joker_2",
        "joker2-mcp", "--dcs-dir", "C:/Users/you/Saved Games/DCS"
      ]
    }
  }
}
```

Standalone CLI utilities are available under `dcsctl`:

```powershell
uv run dcsctl capabilities
uv run dcsctl dcs locate --json
uv run dcsctl bridge install
```

## Repository Layout

- `src/dcsctl/core/` — pure, simulator-agnostic models, radar/PID/CMS math, safety guards, and workflow specs (Slate-managed).
- `src/dcsctl/assists/` — co-pilot assist controllers:
  - `auto_cms.py` (Auto-CMS loop)
  - `auto_radar.py` (Smart Radar Lock / targeting)
  - `flight_engineer.py` (power modes and engine/energy alerts)
  - `winchester.py` (auto weapon switch when a missile type runs dry)
  - `checklist_runner.py` (guided / auto checklist execution)
  - `solver_runner.py` (closed-loop waypoint PID, auto-dodge, radar grid runner)
  - `combat_profiles.py` (shared per-aircraft radar/weapon profile tables)
- `src/dcsctl/adapters/` — DCS bridge & DCS-BIOS mirror, live World Engine (`world_state.py`), chat UI, HUD/helmet overlays, voice/TTS, LLM assistant, and MCP server.
- `src/dcsctl/sims/` — lazy-loaded optional simulator adapters (`bms.py`, `nuclear_option.py`).
- `src/dcsctl/lua/` — DCS Saved Games hooks (`dcsctl-hook.lua`, `dcsctl-chat-hook.lua`).
- `plugins/` — external, non-Python game-side plugins (`plugins/nuclear-option-telemetry/` C# BepInEx 5 exporter for Nuclear Option).
- `slate/` — Slate v3 node specs and compiled flows for managed modules.
- `docs/` — architecture notes, product scope, and reference docs.

## Building & Development

See [BUILD.md](BUILD.md) for development prerequisites and targets (`uv run python scripts/build.py`).
For project scope, roadmap, and detailed notes, see:
- [docs/product-scope.md](docs/product-scope.md)
- [docs/multi-sim-architecture.md](docs/multi-sim-architecture.md)
- [docs/chat.md](docs/chat.md)
- [docs/commands.md](docs/commands.md)
- [BUILDLOG.md](BUILDLOG.md)

## License & Notice

Original code in this repository is licensed under the GNU General Public License v3 or later ([LICENSE](LICENSE)).

Independent open-source project; not affiliated with Eagle Dynamics, Benchmark Sims, or Shockfront Studios. Joker uses exposed user-installed Lua, shared-memory, and BepInEx export interfaces without patching game binaries or enabling multiplayer automation. See [docs/legal.md](docs/legal.md).
