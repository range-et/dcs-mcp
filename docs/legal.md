# Legal working assumption and integration boundary

This is the project's working assumption, recorded so contributors know where the
boundary is. It is not legal advice and not legal clearance. Eagle Dynamics has not
reviewed or approved this project. Tracking issue: [#3](https://github.com/range-et/dcs-mcp/issues/3).

## Working assumption

DCS World provides Lua extensibility and export facilities (`Export.lua` and its export
environment) for user scripts. We assume that using those exposed interfaces from a
Lua bridge that the user installs is permitted.

## Integration boundary

- **Runtime integrations.** DCS-BIOS is the primary telemetry/command backend. Our own
  GPLv3 supplementary Lua stays separate: a GUI hook for lifecycle/screenshots and,
  only for identified export gaps, a removable script chained into `Export.lua` without
  replacing integrations. Supplement requests are versioned and allowlisted; no arbitrary
  or remote Lua is executed. DCS-BIOS is not bundled or modified by this decision.
- **Python.** Orchestrates DCS-BIOS and supplementary Lua. It does not patch,
  inject into, reverse engineer, or read the memory of the DCS process.
- **Restrictions stay in place.** No bypassing DRM, multiplayer or server export
  restrictions, or restrictions on hidden state. Data that DCS or a server withholds is
  reported as unavailable.
- **No proprietary assets.** No DCS, module, or TrackIR files are bundled; test fixtures
  are synthetic. The TrackIR SDK is not used.
- **Separate adapters.** Controller diagnostics use Windows input APIs. Binding setup
  reads and, with preview and backup, edits the user's own local DCS input configuration
  files. Neither capability comes from `Export.lua`, and the Lua bridge is not a binding
  API.
- **Licence scope.** The GPL governs our code only. It grants no permissions for DCS
  World, its modules, or TrackIR.

## Still open

- Commercial or monetized redistribution (including donations), and whether the DCS
  EULA's Program Utilities / New Game Materials conditions (§4.1: freeware, attribution,
  ownership) attach to public releases. Get written clarification from Eagle Dynamics
  before any such step. Module-specific terms for F-15C/FC3, P-51D, and F-14 apply too.
- Any technique outside the boundary above. None is planned; each would need its own
  review.
- Sending screenshots to an AI provider (provider terms, visible usernames or chat).
- Later automated cockpit inputs, especially in multiplayer, where server rules apply.
- Reusing DCS-BIOS code (GPLv3 obligations apply if we copy or adapt it).
- Licence variant: currently `GPL-3.0-or-later`; the owner has not decided whether to
  keep it or switch to `GPL-3.0-only` before the first release.
