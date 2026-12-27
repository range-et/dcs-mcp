# DCS lifecycle exploration (2026-11-13)

Feasibility slice, not a supported feature. Observed on DCS World 2.9.30.28738
standalone (`<DCS_INSTALL>`, `bin-mt\DCS.exe`), Windows 11, with a saved DCS login and
the user's existing DCS-Skunkworks DCS-BIOS install.

## What worked end to end

`dcsctl bridge install`, then

```text
dcsctl dcs session --mission "<install>\Mods\aircraft\F-15C\Missions\QuickStart\F-15C - Syria - Free Flight.miz" --screenshots DIR
```

| t (s) | Phase | Evidence |
|---|---|---|
| 0 | launched | `DCS.exe --no-launcher "<mission>.miz"` |
| 30 | loading | dcs.log `Login success.`, `loadMission <path>` |
| 149 | briefing (paused) | dcs.log `Control passed to the player`; hook `paused=true model_time=0.0` |
| 152 | flying | hook `unpause` → `Sim.setPause(false)`; `model_time` advancing |
| 162 | telemetry | DCS-BIOS TCP 7778 and UDP 239.255.50.10:5010: `_ACFT_NAME=F-15C`, ALT ≈ 5200 ft |
| 174–192 | exited | hook `quit` → `Sim.exitProcess()`; dcs.log `=== Log closed.` |

## Findings

- `--no-launcher` skips the built-in launcher. Without it, DCS shows the launcher and
  relaunches itself with `--restarted` after Play.
- A positional `.miz` argument loads that mission in single player right after GUI
  init, skipping the main menu. Not documented by ED; may change.
- "Control passed to the player" means loaded and paused at the briefing, not flying.
- Hook scripts cannot reach the Mission Editor's `me_mission.play` (isolated
  environment and module cache). The only other route, `net.dostring_in`, is documented
  as obsolete/unsafe and needs an autoexec.cfg opt-in; not used.
- DCS-BIOS sends nothing while the sim is paused.
- Full-desktop screenshots capture other windows, so they are not used.
  `Sim.makeScreenShot` captures only the game render; at the main menu that render
  shows the DCS account name.

## Changes made to Saved Games

Only `Scripts\Hooks\dcsctl-hook.lua` and a `dcsctl\` status folder (plus game screenshots
in `ScreenShots\`). Export.lua and DCS-BIOS are read, never written.
`dcsctl bridge uninstall` removes the hook and status files; a foreign file with the same
name is backed up under `dcsctl\backup\` before install and left there.
