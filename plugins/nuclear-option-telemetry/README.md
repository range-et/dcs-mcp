# Nuclear Option Read-Only Telemetry Exporter (Optional)

Optional **BepInEx 5** plugin source (`JokerTelemetryPlugin.cs`) that exports live single-player flight, missile-warning, radar-warning, and countermeasure state from Nuclear Option to Joker 2 (`dcsctl`).

## Safety & Scope

- **Strictly read-only:** Reads `Aircraft`, `MissileWarning`, `knownRadarSources`, and `CountermeasureManager` via reflection at **5 Hz**. Never invokes Harmony patches, never mutates game state, and **never modifies `NuclearOption.exe` or `Assembly-CSharp.dll`**.
- **Single-player only:** Only emits telemetry when `GameManager.gameState == GameState.SinglePlayer`. If `GameState.Multiplayer` is detected, the plugin immediately removes any telemetry file and disables itself for the session.
- **Atomic file writes:** Writes UTF-8 JSON to `%LOCALAPPDATA%\dcsctl\nuclear_option\telemetry.json.tmp` and atomically replaces `%LOCALAPPDATA%\dcsctl\nuclear_option\telemetry.json`.

## Prerequisites

1. **Nuclear Option** installed via Steam (auto-discovered via Steam `libraryfolders.vdf`, or set `NUCLEAR_OPTION_DIR` in `.env`).
2. **BepInEx 5.4.x** (x64) installed in the Nuclear Option game directory.
3. **.NET SDK 8+** (or .NET Framework 4.7.2 / Mono C# compiler) to build the DLL locally from `JokerTelemetryPlugin.csproj`.

## Build Instructions

`JokerTelemetryPlugin.csproj` is checked into this directory and reads `NUCLEAR_OPTION_DIR` (or `-p:GameDir=...`), falling back to `C:\Program Files (x86)\Steam\steamapps\common\Nuclear Option`.

Build in Release mode (or via the repo build CLI):

```powershell
uv run python scripts/build.py plugin --strict-plugin --install
# or directly:
dotnet build plugins/nuclear-option-telemetry/JokerTelemetryPlugin.csproj -c Release -p:GameDir="<Nuclear Option>"
```

## Install & Uninstall

- **Install:** Copy `bin\Release\netstandard2.1\JokerTelemetryPlugin.dll` into:
  ```text
  <Nuclear Option>\BepInEx\plugins\JokerTelemetryPlugin.dll
  ```
- **Verify:** Launch a **single-player** Nuclear Option mission and confirm that `%LOCALAPPDATA%\dcsctl\nuclear_option\telemetry.json` updates at 5 Hz.
- **Uninstall:** Delete `<Nuclear Option>\BepInEx\plugins\JokerTelemetryPlugin.dll`. No game files are altered.

## Telemetry JSON Schema

```json
{
  "timestamp": 1798274400.25,
  "aircraft": "FS-12 Revoker",
  "session": "Free Flight",
  "airborne": true,
  "paused": false,
  "multiplayer": false,
  "ias_kt": 412.5,
  "altitude_agl_ft": 3450.2,
  "heading_deg": 270.0,
  "gear_down": false,
  "gun_rounds": 450,
  "missiles": 6,
  "stores": "4x IRM-S2, 2x Scythe",
  "incoming_seekers": ["IR"],
  "radar_warning": false,
  "active_cm": "flares",
  "flare_count": 24,
  "chaff_count": null,
  "threat_bearing_deg": 185.0,
  "emitters": 1
}
```

- `incoming_seekers` values: `"IR"`, `"ARH"`, `"SARH"`, `"ARAD"`, `"Laser"`, `"Optical"`.
- `active_cm` values: `"flares"`, `"jammer"`, `"chaff"`, or `""`.
- Consumed automatically by `dcsctl.sims.nuclear_option.NuclearOptionPlugin` (`read_telemetry_file` / `parse_telemetry_json`) and Joker's stateful Auto-CMS planner (`plan_nuclear_option_cms`).
