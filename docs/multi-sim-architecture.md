# Multi-Sim Modular Architecture (DCS World, Falcon BMS 4.38, Nuclear Option)

Architectural direction (2026-12-26): grow Joker cleanly beyond DCS World into **Falcon BMS 4.38** and
**Nuclear Option** while keeping every optional simulator and optional voice/TTS stack strictly
modular so users only install and enable the simulators they fly.

## Design Principles

1. **Sim-Agnostic Pure Core (`src/dcsctl/core/assists.py`):**
   - `FlightContext`, `ThreatState`, `AssistDecision`, `decide_auto_cms()`, and
     `format_flight_context()` are completely simulator-neutral.
   - Voice wake-word (`core/voice.py`), female neural TTS (`adapters/tts.py`), LLM routing
     (`adapters/sim_assistant.py`), co-pilot assists (`assists/auto_cms.py`,
     `assists/auto_radar.py`, `assists/flight_engineer.py`, `assists/winchester.py`,
     `assists/checklist_runner.py`, `assists/solver_runner.py`), and MCP jack-in
     (`adapters/mcp_server.py`) operate over these shared contracts.
2. **Lazy Optional Sim Plugins (`src/dcsctl/sims/` + `src/dcsctl/adapters/sim_registry.py`):**
   - `dcsctl.sims.SimPlugin` defines the minimal adapter protocol:
     `detect_install()`, `is_running()`, `read_state()`, `list_controls()`, `execute_control()`,
     and `dispense_cms()`.
   - Optional plugins (`dcsctl/sims/bms.py`, `dcsctl/sims/nuclear_option.py`) are **never
     imported** unless enabled in `ChatSettings.enabled_sims` (default `("dcs",)`).
   - Optional voice/TTS extras live in `pyproject.toml`:
     - `uv sync --extra voice` (Faster-Whisper CPU STT + `sounddevice`)
     - `uv sync --extra tts-kokoro` (Kokoro-82M ONNX female neural TTS + `sounddevice`, falling
       back cleanly to Windows SAPI when omitted).
3. **Dev vs Prod Profile Isolation (`--profile prod|dev` / `DCSCTL_PROFILE`):**
   - `prod` (default): `%LOCALAPPDATA%\dcsctl\chat` — stable, verified flight profile.
   - `dev`: `%LOCALAPPDATA%\dcsctl\dev` — isolated store, traces, settings, and MCP/automated tests.

## Simulator Transports & Boundaries

| Simulator | Telemetry & Threat Source | Control Catalog & Dispatch | Auto-CMS Strategy |
| --- | --- | --- | --- |
| **DCS World** (default) | `dcsctl-hook.lua` (`status.txt`, `tactical.tsv`, `LoGetSnares`, `LoGetPayloadInfo`, `LoGetTWSInfo`) + DCS-BIOS TCP mirror | Installed `catalog-*.tsv` + DCS-BIOS JSON + clickable `a_cockpit_highlight` 3D fallback | Deterministic `AutoCmsController` via `dcs_tools.execute` (cooldown + bingo alerts) |
| **Falcon BMS 4.38** (optional, auto-discovered / `FALCON_BMS_DIR`) | Read-only Win32 Shared Memory (`FalconSharedMemoryArea`, `FalconSharedMemoryArea2`, `FalconIntellivibeSharedMemoryArea`) — 60 Hz flight, 5-line DED, RWR `missileLaunch`/`lightBits2.Launch`, `ChaffCount`/`FlareCount` | Live `.key` parser (`BMS - Full.key` → `BMS - Flightdeck.key` → `BMS - Auto.key`) + Win32 hardware scancode `SendInput` (with `KEYEVENTF_EXTENDEDKEY`) | `decide_auto_cms` → `SimCMSUp` / `SimSlapSwitch` / `SimDropChaff` / `SimDropFlare` |
| **Nuclear Option** (optional, auto-discovered / `NUCLEAR_OPTION_DIR`) | Optional read-only single-player-only BepInEx 5 telemetry bridge (`plugins/nuclear-option-telemetry/JokerTelemetryPlugin.cs`) writing local JSON (`Aircraft`, `MissileWarning` seeker `IR`/`ARH`/`SARH`, `CountermeasureManager` active station + ammo) | Live Rewired XML parser (`HKCU\Software\Shockfront\NuclearOption`) + default binding map + Win32 `SendInput` (eject & weapon release guarded by Repeat-Call / Eager mode) | `plan_nuclear_option_cms`: checks active station vs seeker (`IR` → flares, `ARH`/`SARH` → jammer/chaff), cycles `Next Countermeasure` (`V`) if mismatched, then fires `Countermeasures` (`X`) |

## Boundaries Preserved

- Zero on-disk binary patching of `DCS.exe`, `Falcon BMS.exe`, `NuclearOption.exe`, or game DLLs.
- Auto-CMS and all cockpit automation remain strictly single-player, airborne (`AGL >= 50 ft`),
  unpaused, opt-in, and cooldown-bounded.
