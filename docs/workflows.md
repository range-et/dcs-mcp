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

## Registered workflows

### F-15C / FC3 family (`F-15C`, `Su-27`, `Su-33`, `MiG-29`, `A-10A`, `Su-25/T`, `J-11A`)
- `cold_start` — Electrical power, canopy close, throttle idle (`+1.0`), combined engine start, and `> 60%` RPM stabilization.
- `takeoff` — Takeoff flaps, max thrust (`-1.0`), gentle `+0.15..+0.20` rotation at `~75 m/s` IAS, gear/flaps cleanup, and climb-thrust reduction out of afterburner.
- `landing` — Navigation/ILS approach mode, speedbrake deceleration `< 125 m/s`, gear & landing flaps, `~70–75 m/s` (`20–22` unit AoA) final, flare, idle, and braking.
- `radar_lock` — BVR RWS/TWS (`> 10 nm`) and instant WVR dogfight ACM modes (`Vertical Scan`, `Bore`), `Target Lock`, `Weapon Change`, and shoot-cue launch.
- `waypoint_flight` — Stepped-simulation route gate interception (`mission_targets`) with bounded `±0.01..±0.03` roll pulses and altitude/airspeed management.

### F-14B / Heatblur Tomcat (`F-14B`, `F-14A-135-GR`, `F-14BU`)
- `cold_start` — NATOPS pilot + Jester cold start: parking brake, oxygen, canopy, right-then-left engine crank to `62–78%` idle RPM (`3000 psi` hyd), SAS switches, air source `BOTH`, and `Master Reset`.
- `carrier_launch` — Supercarrier deck taxi (wings overswept until spotted on catapult), wing sweep `AUTO` + `Master Reset`, full flaps, nose strut kneel, catapult hookup, MIL/AB run-up, and `Catapult Salute`.
- `landing` — Jester `case1 recovery` / `ground landing`, arresting hook, speedbrake/gear `< 250 kt`, full flaps & Direct Lift Control (DLC) `< 225 kt`, and `15`-unit on-speed AoA glidepath.
- `radar_lock` — Master Arm cover/switch, stick weapon selector (`AIM-54`/`AIM-7`/`AIM-9`/`Gun`), Pilot ACM auto-lock (`PAL` 15 nm, `VSL`/`PLM` 5 nm), and Jester BVR (`TID range`, `WCS`, `STT target`).

### F/A-18C Hornet (`FA-18C_hornet`, Chuck's Guide)
- `cold_start` — Battery & APU ON (`APU READY`), right engine crank at `>= 25%` RPM, DDIs/AMPCD/HUD/OBOGS, `360°` Bleed Air cycle to `NORM`, INS `CV`/`GND` + `STD HDG` (`IFA`), left engine crank, `HALF` flaps, `FCS RESET`, `FCS BIT`, and `T/O TRIM`.
- `takeoff` — Shore takeoff: Anti-Skid `ON`, `HALF` flaps, NWS lineup, hold brakes to `80%` RPM then MAX AB, pull to `7°` AoA at `~150 kts`, gear up `< 240 kts`, and flaps `AUTO`.
- `carrier_launch` — Supercarrier deck taxi (wings folded, `INS IFA`, Anti-Skid `OFF`, `HOOK BYPASS CARRIER`, `NWS HI` `±75°`), spread & lock wings, `HALF` flaps + `16–19°` `T/O TRIM`, `Launch Bar` extend/hookup, MIL/AB run-up, `Catapult Salute`, and `20°` clearing turn (`500 ft / 300 kts` within `7 nm`).
- `landing` — Carrier Case I & airfield recovery: Anti-Skid `OFF`, `Hook Lever` DOWN + `CARRIER` bypass, speedbrake break `< 250 kts`, gear down + `FULL` flaps, pitch-trim into HUD `8.1°` AoA E-bracket, throttle for meatball, and MIL power bolter protection on trap.
- `radar_lock` — AN/APG-73 BVR (`Sensor Control Right` → RDR ATTK, `Radar Elevation`, `TDC Depress` once=`LTWS` / twice=`STT`), JHMCS helmet auto-lock (`Sensor Control Fwd` `< 0.8s` `HACQ` 10 nm / `> 0.8s` `LHACQ` 40 nm), and HUD ACM (`BST` → `Aft` `VACQ` / `Left` `WACQ`, or `GACQ` gun), plus HOTAS `AMRAAM`/`Sidewinder`/`Gun` selection.

### P-51D / TF-51D Mustang
- `cold_start` — Battery, generator, fuel shut-off & booster, mixture cut-off, 3–4s prime, starter crank, and mixture `RUN` on catch.
- `takeoff` — `5°` right rudder trim, stick-aft tailwheel lock, smooth manifold advance toward `61" Hg / 3000 RPM` with right rudder, and gear retraction on positive climb.
- `landing` — `2700 RPM`, gear down `< 170 mph`, progressive full flaps `< 165 mph`, `110–120 mph` final, three-point flare, stick-aft rollout, and gentle braking.
- `weapons_attack` — Gun safety switch, K-14 gyro gunsight power & wingspan ranging, stabilized tracking, and trigger fire.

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
