# Mission-agent acceptance — 2026-11-25

**Passed once in live DCS:** an OpenRouter model launched the mission, cold-started
both engines, took off and crossed both waypoint gates through Joker. The runner
then shut DCS down. The independent telemetry evaluator reports `passed: true` for
`waypoints-08`; this is not inferred from the model's success claim.
The current owner constraint is **no hardcoded aircraft action sequences**. Procedures
are text instructions interpreted by the OpenRouter model. See [the interface guide](mission-agent.md).

## Environment and fixtures

- Windows, DCS World **2.9.31.29434**, F-15C, Syria terrain.
- Controller disconnected by the owner. No keyboard/joystick/UI piloting in these trials.
- Models: `google/gemini-2.5-flash`, `openai/gpt-4.1`, `openai/gpt-5.4`, and
  `nvidia/nemotron-3-ultra-550b-a55b:free` and
  `baidu/ernie-5.5-flash-preview:free` through OpenRouter.
- Source: installed `F-15C - Syria - Cold Start.miz`, SHA-256
  `34fecdccecf2ec615f9e77a3bd9064149c890c4f203828036cc3ff6b94068c30`.
- Flight fixture: local `Saved Games/DCS/Missions/JokerBench/cold-waypoints-03.miz`, SHA-256
  `fded1a225d7f6a743ebf73e64963b143b75f158a464a9d468403ba2c7cc83a2b`.
  Prepared by `scripts/prepare_cold_waypoint.py` using recorded Ramat David runway geometry.
  Cold on runway 33, heading 326.6 degrees, 4000 kg internal fuel, no pylons, zero wind.
  No mission triggers, invulnerability, unlimited fuel, taxi or landing objective.
- Two gates, fixed before flight: world x/z `(-249945.2135,-81152.7175)` then
  `(-241959.2001,-81625.5705)`, radius 1000 m, altitude 1000–2200 m MSL.
  Finish airborne above 300 m AGL. Verify cold initial state, both engines started,
  takeoff, ordered gate crossings and owned-process shutdown from recorded telemetry.
- `flight_step` pauses DCS between model decisions. These are **stepped-simulation**
  trials, not real-time autonomous piloting. It applies a simultaneous input vector;
  it contains no flight planner, stabilization controller or aircraft procedure.

Evidence lives under `%LOCALAPPDATA%/dcsctl/mission-runs/`. JSONL records contain
model calls, tool requests/results and sampled telemetry. Later records also include
source hashes and provider-reported usage. Credentials are excluded/redacted.

## Accepted run: waypoints-08

- Model: `baidu/ernie-5.5-flash-preview:free` through OpenRouter, reasoning effort
  medium, response budget 4096, temperature 0. The prompt is
  [preserved as a template](prompts/f15c-cold-waypoints.txt); only the local mission
  path is replaced. All control decisions and corrections came from the model.
- No human/controller/UI flight inputs, external actuator calls, or mid-run prompt
  changes. Mission startup and shutdown were unattended. Test setup prepared the
  fixture and installed the hook before the run.
- First qualifying gate samples: gate 1 at **949.50 m / 1602.83 m MSL**, simulator
  time 201.140 s; gate 2 at **991.43 m / 1884.65 m MSL**, time 249.725 s. Both satisfy
  the predeclared 1000 m radius and 1000–2200 m altitude band in order. These are the
  first sampled crossings, not the minimum distances reached afterward.
- Final state: **1863.76 m AGL**, **174.82 m/s IAS**, pitch **1.02 degrees**, bank
  **20.61 degrees**, vertical speed **-5.71 m/s**. DCS owned process closed successfully.
- 543 observations, 252.217 simulator seconds, maximum sampling gap 1.011 simulator
  seconds, 40 bounded flight steps. Wall time including launch/cleanup was 785.31 s
  (13.09 minutes). 70 model responses, median latency 7.015 s, maximum 25.781 s.
  Provider-reported model cost was USD 0 for this free endpoint.
- Four tool calls were rejected: two string-valued numeric arguments and two
  ordinary commands while paused. The model corrected them through the tool
  responses. Rejections are retained; this was not an error-free transcript.
- Package source hashes at launch match the runtime source at acceptance. The
  installed hook matches after newline normalization. Exact hashes, settings,
  errors and timestamps are in [provenance](evidence/waypoints-08-provenance.json).

Read the [independent evaluation](evidence/waypoints-08-evaluation.json) and
[recorded trajectory](evidence/waypoints-08.png). Full raw evidence remains local in
`waypoints-08.jsonl`, with the exact submitted `waypoints-08.txt` alongside it.

**Limit:** one successful cold-on-runway, stepped-simulation benchmark. This does
not establish repeatability, real-time piloting, taxi, landing, other aircraft,
small-model NLP correctness, or combat acceptance. Those issues remain open.

## Trials and incorporated feedback

| Record | Observed result | Disposition |
| --- | --- | --- |
| `cold-start-01` | Literal parser rejected escaped physical newlines in an installed mission dictionary. | Parser corrected; LF/CRLF/CR regression cases added. No mission pass. |
| `cold-start-02` | Model omitted electrical power and repeatedly waited. | Prompt and diagnosis guidance corrected; development run stopped. No pass. |
| `cold-start-03` | Electrical power/canopy operated; right engine reached idle, left did not. | Preserve failure; use the installed combined engine-start control rather than interrupting startup with the other engine's command. |
| `cold-start-04` | Gemini started both engines from cold; both reached 67.03% RPM, about 502 C, stationary. Owned DCS process closed. | **Cold-start capability observed.** No takeoff attempted. |
| `waypoints-01` | Provider returned multiple discovery calls despite single-call preference; runner stopped before startup. Initial fixture also retained an obsolete `psi` orientation. | Allow read-only batches; reject mutating batches before dispatch. Correct fixture heading/psi together. |
| `waypoints-02` | Gemini started both engines but kept waiting at idle. | Cancelled through the run cancellation file; not an unattended flight pass. Switch mission planner and compact redundant observations. |
| `waypoints-03` | GPT-4.1 reached stable idle, then incorrectly concluded lack of thrust without advancing throttle. Independent evaluator rejected it. | Mark unverified engine placeholder fields and clarify expected idle versus acceleration in the text prompt. |
| `waypoints-04` | A status-file replacement race aborted a still-running step; model retried before its bounded completion. | Retry read-side timestamp observation across publication gaps. Report an active step and remaining sim time. Add regression and retain no automatic actuator retry. |
| `waypoints-05` | GPT-4.1 cold-started, took off and retracted gear through Joker. It left full thrust on, reached about 385 m/s, missed the altitude gates, and rolled to 145 degrees of bank. | **Takeoff observed, route failed.** Preserve failure. Supply measured control sensitivity in text guidance, compact only validated engine fields, expose actual mission-route geometry separately, and evaluate a stronger planner. |
| `waypoints-06` | GPT-5.4 cold-started, took off and crossed gate 1 at 1567 m MSL. Gate 2 was missed by 48.66 m beyond its 1000 m radius. The model recognized the miss and began a controlled recovery, but OpenRouter returned HTTP 402. DCS shut down cleanly. | **Incomplete route; independent evaluator rejected it.** 611 recorded observations, 266.157 simulator seconds, maximum sample gap 1.021 seconds. No operator flight input or mid-run instruction. Preserve the exact prompt and add the early-intercept lesson to the next prompt. A free-model probe succeeded, allowing another trial without changing credentials. |

`waypoints-07` used Nemotron Ultra's free endpoint. Both engines reached idle, but
the model repeatedly omitted the `axes` array while claiming in its rationale to
apply maximum throttle. Inputs remained unchanged, and mutating batches were
rejected. This development trial was cancelled without takeoff; cleanup closed DCS
and the independent evaluator rejected it. No prose was converted into an actuator.
A subsequent ERNIE tool-format probe correctly supplied the structured axes array.

The HTTP 402 in `waypoints-06` does not establish that the account was entirely
empty: a subsequent small paid request succeeded, and the credits endpoint reported
less than USD 1 remaining. The prior run's reported cost was USD 4.183058, exceeding
the remaining credit for a comparable retry, so free trials were used next.
The original 402 response body was not retained, so its exact billing
subtype is unknown.

Raw `EngineStart`, `HydraulicPressure` and `FuelConsumption` exports were zero in
working F-15C startup observations. RPM, temperature and changing fuel mass are the
validated engine observations here. Unverified placeholders are retained in raw
evidence but excluded from the model's compact control view. The API comments label
AOA/sideslip as radians, but ground values exceeded the angular range; these are
now labelled raw with unverified units, rather than silently converted.

## Implementation checks

- 1,480 tests passed, 100% statement/branch coverage (`checks-09.txt`).
- Ruff, formatting and strict mypy checks passed.
- Lua lint: zero warnings/errors; actual Lua hook exercised against synthetic APIs.
- Ten focused mission mutations killed (`mission-mutations-03.json`), including
  permission/session checks, duplicate axes, cancellation, duration bounds,
  completion/pause acknowledgement and rejection of mutating model batches.
- Final wheel build and isolated Python 3.14 installation smoke test passed after
  implementation changes, verifying the ten public mission-tool schemas and packaged Lua.

These checks establish implementation behavior, not success in the simulator.
The broad takeoff/landing training target (#64), combat-drone target (#65), and
small-model language semantics (#52) remain separate open acceptance work.

## Review follow-up

After correcting the evaluator to sort observations by simulator timestamp within
one session, the original `waypoints-08.jsonl` was reevaluated without running DCS.
It still passes all gates with the same crossing times and final state. The
[reviewed evaluation](evidence/waypoints-08-reviewed-evaluation.json) preserves this
result separately. The lifecycle and interrupted-step fixes have synthetic
regression coverage; this reevaluation is not a new flight with those fixes.
