# Aircraft workflow protocols

Product boundaries are defined in [product-scope.md](product-scope.md). Joker workflows are
**read-only, manual-grounded procedure protocols** hydrated at runtime with the pilot's
installed DCS controls, physical keyboard/HOTAS keybinds, and telemetry verification
checkpoints.

Workflows **never** auto-execute a hardcoded macro or aircraft action sequence. Both
small local models (such as Liquid AI LFM), cloud/mission agents on OpenRouter, and
human pilots use the same `list_workflows` / `get_workflow` surface so an agent or
pilot gets the exact phase-by-phase protocol, resolved `command_id`s, physical keybinds,
and telemetry fields in **one read-only call** instead of burning multiple turns
guessing control names.

## Registered workflows (74 Chuck's Guide & installed-manual protocols)

Use `joker2 workflows` (or `/workflows [aircraft]` in chat) for the complete live listing across all **74** registered protocols. Highlights by family:

### F-15C / FC3 & FC2024 family (`F-15C`, `Su-27`, `Su-33`, `MiG-29A/G/S`, `A-10A`, `Su-25`, `Su-25T`, `J-11A`, `F-5E-3_FC`, `F-86F_FC`, `MiG-15bis_FC`)
- `cold_start`, `takeoff`, `landing`, `radar_lock`, `wvr_radar` (`F-5E-3_FC`), `tgp_lgb` (`Su-25T` Shkval/laser), `sead_harm`, `defensive_ecm`, `navigation_ils`, `carrier_launch` (`Su-33`), `waypoint_flight`.

### F-14A / F-14B / F-14BU Heatblur Tomcat (`F-14B`, `F-14A-135-GR`, `F-14BU`)
- `cold_start`, `carrier_launch` (`Catapult Salute`), `landing`, `radar_lock`, `tgp_lgb` (LANTIRN pod power, unstow, laser arm, Jester zoom/designate, bomb wing sweep, HUD A-G), `defensive_ecm`, `navigation_ils`, `aar_refuel`.

### F-16C Block 50 Viper (`F-16C_50`)
- `cold_start`, `takeoff`, `landing`, `radar_lock`, `tgp_lgb` (RIGHT HDPT Litening, Laser Arm, A-G), `sead_harm` (LEFT HDPT HTS, HARM), `defensive_ecm`, `navigation_ils`, `aar_refuel`.

### F/A-18C Hornet (`FA-18C_hornet`, Chuck's Guide)
- `cold_start`, `takeoff`, `carrier_launch` (Supercarrier deck taxi, wings spread/lock, `HALF` flaps + `T/O TRIM`, Launch Bar hookup, MIL/AB run-up, `Pilot Salute`), `landing`, `radar_lock`, `tgp_lgb` (ATFLIR ON, LTD/R ARM, A/G), `sead_harm`, `sead_antiship` (Harpoon), `defensive_ecm`, `navigation_ils`, `aar_refuel`.

### A-4E-C Skyhawk, F-22A Raptor & P-51D / TF-51D Mustang
- `A-4E-C`: `cold_start`, `carrier_launch` (`Pilot Salute`), `landing`, `sead_harm` (AGM-45 Shrike), `weapons_attack`, `defensive_ecm`, `navigation_ils`.
- `F-22A`: `cold_start`, `takeoff`, `landing`, `radar_lock`, `defensive_ecm`, `navigation_ils`.
- `P-51D` / `P-51D-30-NA` / `TF-51D`: `cold_start`, `takeoff`, `landing`, `weapons_attack` (K-14 gyro gunsight), `navigation_ils`.

## Shared access across Chat, CLI, Mission Runner, and MCP

- **Joker Chat & In-Game Chat:**
  - `/workflows` or `/workflows F-14B` — list workflows offline or live.
  - `/workflow F-15C lock on an enemy` or `/workflow F-14B carrier` — display every phase hydrated with your keyboard/HOTAS bindings and telemetry checks.
  - Natural language (`"how do I lock an enemy in the F-15?"`, `"walk me through F-14 carrier launch"`) — `sim_assistant` calls `get_workflow` on Turn 1 (automatically pre-registering live executable `command_id`s in `discovered`).
- **Terminal CLI:**
  - `joker2 workflows --dcs-dir "$env:USERPROFILE/Saved Games/DCS" --aircraft F-14B`
  - `joker2 workflows --dcs-dir "$env:USERPROFILE/Saved Games/DCS" --aircraft F-15C --workflow radar_lock`
- **MCP (`joker2-mcp` / `dcs-mcp`) & Mission Agent (`joker2 mission`):**
  - `list_workflows(aircraft="")` and `get_workflow(workflow="...", aircraft="")`.
