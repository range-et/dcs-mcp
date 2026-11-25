# Model-directed missions through Joker

The current scope is defined in [product-scope.md](product-scope.md). This interface
lets an OpenRouter model choose DCS actions through the same installed command
catalogue used by Joker chat and MCP. Aircraft procedures belong in a text prompt.
The application does not contain a cold-start, takeoff or waypoint-flight sequence.

## Public interface

`joker2 mission tools` prints the typed tool schemas. `joker2 mission call <tool>
--arguments '<JSON object>'` calls one tool directly; `--file arguments.json` avoids
terminal quoting. The mission tools use the existing Joker profile and cockpit
command permission in Settings. OpenRouter credentials use the existing local
credential store/environment, never a prompt or a checked-in file.

- `mission_briefing`: read a `.miz` briefing and player route as literal data.
- `mission_start`: launch the specified mission, initially paused, and wait for a
  fresh cockpit session. Requires the current bridge installed with DCS closed.
- `mission_stop`: gracefully shut down the DCS process owned by the mission tools.
- `mission_pause`: pause/resume single-player simulation.
- `flight_observe`: fresh ownship position, attitude, velocities, engines,
  mechanical state, navigation and static nearest-airfield runway geometry.
- `search_commands` / `execute_command`: discover and use installed controls with
  typed arguments, explicit aircraft/session and the existing execution checks.
- `observe_after`: wait up to 15 wall-clock seconds, then observe.
- `flight_step`: apply up to four discovered axes simultaneously, advance up to
  10 **simulator** seconds, then pause and observe. Axes persist. This is a bounded
  input primitive, without stabilization, waypoint selection or flight policy.
- `finish`: record the model's stated outcome. This is explicitly a claim, not
  independent acceptance evidence.

Terminal, MCP and the mission runner share these services. In the Joker window,
`/mission start <path>`, `/mission briefing <path>`, `/mission stop`, `/mission pause`,
`/mission resume`, `/mission step <JSON>`, and `/flight` expose lifecycle/observation directly. Existing
catalogue commands expose the same aircraft controls.

## Running a model

```powershell
joker2 mission run --instructions .\procedure.txt `
  --model baidu/ernie-5.5-flash-preview:free --reasoning-effort medium `
  --output .\trial-001.jsonl --max-steps 450 --max-seconds 3600
```

The runner logs the goal, model calls, tool requests/results and continuous ownship
telemetry. It accepts batches of read-only discovery calls; mission-changing calls
must be separate. It does not automatically retry uncertain aircraft actions.
An elapsed-time limit also cancels a pending mission load or wait. Creating
`trial-001.cancel` beside the log requests cancellation. Cleanup shuts down the
owned DCS process and records any failure. Logs are never overwritten.

`--max-response-tokens` defaults to 4096. Reasoning-capable providers use this budget
for reasoning and visible output together; a tiny budget can leave no usable tool
call. The runner requests exclusion of private reasoning and records only explicit
action rationales and usage metadata. See [OpenRouter's reasoning-token contract](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens).

`flight_step` deliberately freezes the sim while the remote model decides. Report
such runs as **stepped simulation**, never real-time piloting. Regular commands
still require an unpaused session. Exported fields can be unavailable or imperfect;
their presence or an acknowledgement is not proof of the intended physical effect.
Derived waypoint distances/bearings are geometry only. Match goals by coordinates:
DCS exported point numbers can differ from mission-editor point numbers.
`mission_targets` comes from the launched mission's player route; `navigation_targets`
comes from the currently selected DCS navigation mode and may show an approach instead.

## Reproducible flight benchmark

The [F-15C prompt template](prompts/f15c-cold-waypoints.txt) preserves the instructions
used for the accepted `waypoints-08` run, with only the local mission path replaced
by a placeholder. See the [dated evidence and limits](mission-acceptance-2026-11-25.md).
Set that path before running it. Its aircraft procedure and control-response guidance
are interpreted by the model; no application code executes them as a sequence.
The exact submitted prompt remains beside the recorded run.

On the acceptance machine, the fixture and exact prompt are already present. From
the repository, rerun them with a fresh output name:

```powershell
uv run joker2 mission run `
  --instructions "$env:LOCALAPPDATA/dcsctl/mission-runs/waypoints-08.txt" `
  --model baidu/ernie-5.5-flash-preview:free --reasoning-effort medium `
  --output "$env:LOCALAPPDATA/dcsctl/mission-runs/waypoints-replay-01.jsonl" `
  --max-steps 450 --max-seconds 3600
```

The [fixture manifest](evidence/cold-waypoints-03.json) records the installed source,
generated mission hash, runway geometry and fixed acceptance conditions. The `.miz`
remains local; installed DCS mission assets are not bundled with the repository.

`scripts/prepare_cold_waypoint.py` creates a local `.miz` from an installed mission
and recorded terrain runway geometry. It sets cold initial conditions on the
runway, clean F-15C configuration, 4000 kg fuel, zero wind, and two route points.
It disables invulnerability/unlimited fuel and removes mission triggers. It does
not fly the aircraft or add success scripts. A JSON manifest fixes the mission
hash, initial position, waypoint coordinates and acceptance thresholds.

This fixture excludes taxi and landing. It is an initial cold-start/takeoff/route
test, not acceptance of all training missions in issue #64. Its gates require
both engines started, takeoff observed, both waypoints crossed in order within
1000 m and at 1000–2200 m MSL, an airborne finish above 300 m AGL, and shutdown.

```powershell
python scripts/evaluate_waypoint_run.py --log .\trial-001.jsonl `
  --fixture .\cold-waypoints.json --output .\trial-001-evaluation.json
```

Evaluation uses recorded simulator samples, not the model's success statement.
It checks the mission hash and session, and reports telemetry gaps and use of
stepped simulation. Record interventions separately: telemetry cannot establish
that no other client or human supplied input. Preserve failed trials and update
the procedure or implementation from their observed failure before retrying.
