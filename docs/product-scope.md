# Joker: product scope and acceptance contract

Owner direction, 2026-11-25. This is the current product definition. It supersedes
earlier descriptions of a chat-only companion, deferred MCP, mandatory manual
piloting, player-only weapon release, and autonomous DCS flight/combat being outside
scope. Historical acceptance records describe what worked then, not current scope.

## Product

**Joker is a text command-line interface for DCS World, surfaced through the Joker
chat window, with natural language translated into commands by a small LLM.**

Humans and AI use the same command and observation interface. The desktop and
in-game Joker windows are interactive views of that interface. A terminal client
and MCP tools expose the same capabilities to automation; they must not become
separate products with different aircraft support or execution semantics.

The small local LLM (currently the selected LFM candidate) translates natural
language into installed, typed commands and arguments. Explicit slash commands
provide direct access and prompted arguments: `/gear` offers the aircraft's options,
`up` completes the prompt, and `/gear up` expresses the same command in one line.
Typing `/fl` should suggest an available flaps command. Natural language remains a
first-class input; do not replace it with an ever-growing dictionary of sentences.

A stronger model, such as an OpenRouter-hosted LLM, can resolve difficult language
and act as a mission-level agent. These are distinct roles: translating a request
does not itself implement a controller or mission planner. The mission agent must
observe the simulator, decide what to do, issue commands, and observe the result.
It may call typed commands directly through the same public interface; it need not
paraphrase every structured action through the small LLM again.

## Shared interface contract

1. Discover the current aircraft, variant, session and known seat/authority, then
   its installed commands, arguments, units, observations and availability.
2. Accept explicit commands or interpret natural language against those capabilities.
   Handle questions, negation, unsupported states and corrections without changing
   the requested meaning to a convenient available action.
3. Validate semantics, arguments, current permissions, session and capabilities at
   execution. A well-formed model output is not proof of correct interpretation.
4. Execute through the existing DCS-BIOS/native/supplementary adapters. Model output
   never supplies arbitrary executable Lua. Keep transport logic shared.
5. Return structured results and concise readable replies that distinguish proposed,
   sent, observed, failed and unavailable. Acknowledgement is not observed effect.
6. Collect telemetry throughout operations, with source, units, freshness and session
   identity. Do not invent missing state or interpret raw values as physical units
   without a verified conversion. Record actual sampling gaps and rates.
7. Preserve request-linked history, corrections and debug evidence. Distinguish user,
   assistant and debug output visually; keep verbose diagnostics out of normal replies.

Clear supported commands with existing permission should not require redundant
confirmation. Ambiguity still requires clarification. Persist provider configuration
through environment/config settings, expose effective provider readiness, and keep
execution checks independent of debug display. Existing permissions must not be
broadened by settings migration.

Mission lifecycle, mission/slot entry where exposed, flight controls, observation,
aircraft systems, and simulated weapon commands are in scope. Capability gaps needed
for a test become implementation work; they must not be hidden by manual piloting.
Higher-rate control may require bounded local controllers or procedures exposed as
ordinary Joker commands. Their existence, telemetry needs and limits must be recorded;
an LLM tool loop alone is not evidence that continuous control works.

The owner's next requested milestone is an unattended OpenRouter-directed cold
start, takeoff and waypoint mission with the physical controller disconnected.
Mission start/shutdown are included. Aircraft action sequences must not be hardcoded;
any procedural sequence belongs in the model's text instructions, and the model
performs it through public tools while observing the simulator. Generic command
validation, transport, recording and bounded control primitives are implementation,
not an encoded mission script.

## Acceptance ladder

These are required evaluation targets, **not claims of implemented or proven autonomy**.
Start with F-15C/FC3, then reuse the interface across P-51 and F-14 pilot/RIO/Jester
where the specific scenario applies. A first F-15C agent trial need not wait for the
entire aircraft matrix. TrackIR, Touch Portal and TX16S setup are not prerequisites.

### Foundation: commands, language and observation

Test direct and prompted commands, representative natural-language paraphrases,
corrections, semantic rejection, provider fallback and fresh observations end to end.
Use intercepted actuators for erroneous-model tests, then actual-model and live DCS
checks as separate evidence. Retain accepted cases when later features change.

### Lower-end mission target: takeoff and landing through Joker only

Tracked in [issue #64](https://github.com/range-et/joker_2/issues/64).

Select installed takeoff and landing training missions and record their exact files,
versions, aircraft, initial conditions and success criteria before running them.
They may be separate missions. Capture briefing/training requirements needed by the
operator or agent through the public interface; record unavailable information.

The operator or agent must complete the required aircraft-control steps using Joker
commands only. Record whether the run is human-directed or agent-directed; success
with a human deciding commands proves CLI coverage, not autonomous decision-making.
The agent-directed run additionally evaluates the observe/decide/act loop.

Pass requires the scenario's takeoff or landing objective and supporting simulator
evidence, with no manual flight-control input or hidden actuator path. Record any
intervention as an assisted run, not a CLI-only pass. Useful evidence includes the
mission result, aircraft trajectory/state, takeoff transition or landing/rollout
state, command history and failures. Exact performance limits come from the selected
mission and must be fixed before the run, not invented after seeing the result.

### Upper-end mission target: agent enters combat mission and downs a drone

Tracked in [issue #65](https://github.com/range-et/joker_2/issues/65).

Use the owner's described **"seldos" combat mission** as the intended fixture.
Its exact title, `.miz` file, version, aircraft/slot and drone identity are not yet
identified in this scope update. Resolve those details before claiming a trial of
that mission; do not silently substitute a different scenario.

An OpenRouter-hosted or comparable LLM agent should enter/spawn into the mission
through the public interface, actively collect simulator telemetry, choose actions,
issue flight/system/weapon commands, assess results and attempt to shoot down the
simulated drone. Record whether the selected fixture starts airborne or on the ground;
do not silently skip the fixture's required entry or flight steps.

Pass requires evidence that the agent entered the intended aircraft/session and
caused the drone's defeat through supported simulated aircraft actions. Use a
correlated mission event/score or other documented observable result, not the LLM's
success statement or a weapon-command acknowledgement. Record telemetry, decisions,
commands, timeouts, failures and interventions for the whole trial. Record failure
or an unavailable capability honestly; this is an experiment with a measurable
outcome, not a promise of a kill.

The mission agent may choose and release simulated weapons in this test. Earlier
player-only release and blanket exclusions of autonomous DCS combat are superseded.
This is DCS simulator automation, with capability claims limited to tested scenarios.

### What "Joker CLI only" means

All mission-changing actions during the measured run use the public Joker command
surface, whether entered in its window, a terminal client or the shared MCP adapter.
Observations used for decisions use public observation tools and are recorded.
Process installation/startup may be preconfigured and recorded as setup; mission
entry/spawn is part of the upper-end test. If entry needs a manual menu click, record
that gap and an assisted run. Do not count it as a complete end-to-end pass.

No direct keyboard/joystick/UI piloting, private test-only actuator, arbitrary Lua,
teleportation, or scripted target destruction may stand in for missing capabilities.
Existing simulator autopilot or implemented Joker procedures may be used through
the public command surface, with their contribution identified. Human stop/override
remains available and is recorded as an intervention.

## Evidence and execution discipline

For each run record code/configuration revision, mission identity/hash, DCS/BIOS and
model versions, initial conditions, aircraft/seat/session, command and telemetry
timestamps, requested versus selected actions, decision summaries, observed outcomes,
provider latency, interventions and final result. Record explicit decision summaries,
not assumed access to a provider's private reasoning. Keep credentials out of evidence.

Work one feature at a time against the [feature backlog](https://github.com/range-et/joker_2/issues/50).
Capture new feedback as a requirement and regression. Close only with the required
behavioral/model/visual/live evidence; record a blocker and explicit disposition
before moving on if a gate cannot be completed. Unit pass counts, coverage and schema
validity do not substitute for mission results. Retain lint/type/coverage/mutation
gates for implementation changes, and distinguish mocks from actual models and DCS.

## Boundaries and current state

Keep the existing Python package, transports and installed catalogue discovery.
DCS-BIOS remains primary, supplemented by exposed DCS APIs for documented gaps.
No game-binary patching, injection, memory scraping, arbitrary remote Lua, execution
of configuration Lua, or bypass of multiplayer/export restrictions. A general mission
editor remains outside product scope; selecting existing training/combat fixtures
and preparing reproducible test fixtures are in scope.

Controller-configuration work is separate. Aliases and model fine-tuning remain
deferred until labelled replay evidence justifies them. One unattended F-15C
cold-on-runway start, takeoff and two-waypoint flight has passed through OpenRouter
and Joker in stepped simulation; see the [dated evidence](mission-acceptance-2026-11-25.md).
Repeatability, real-time flight, taxi, landing and combat acceptance remain unproven.
See [routing design](routing-spec.md),
[current roadmap](ROADMAP.md), [multi-sim architecture](multi-sim-architecture.md), and [chat usage](chat.md) for implementation details
and dated limitations.

## Multi-sim & training-wheel expansion (2026-12-26)

Owner direction, 2026-12-26: keep DCS World as the primary core adapter while growing Joker's
architecture modularly to support **Falcon BMS 4.38** and **Nuclear Option** as optional,
lazy-loaded simulator plugins (`enabled_sims` in Settings), plus optional deterministic
"training wheel" co-pilot assists (starting with **Auto Countermeasures**) and optional local
neural female TTS (`[tts-kokoro]`). No user is required to install or enable optional simulators
or neural TTS weights. See [multi-sim architecture](multi-sim-architecture.md).

## Overnight & Aircraft Acceptance Gate (2026-12-28)

Owner direction, 2026-12-28:

1. **ZERO Regex for Speech / Natural-Language Routing:** Never use regexes, keyword
   phrase dictionaries, or Whisper homophone lists to interpret, classify, or route
   pilot speech. LLMs (local LLM with real multi-tool dispatch + clean `escalate` to
   frontier/cloud LLM) own natural-language understanding; deterministic code owns
   only structured simulator state/metadata, physics/BRAA math, bounded control
   workflows, and execution safety invariants.
2. **Pre-Built Mission End-to-End Requirement:** To test an aircraft and count Joker as
   passing for that aircraft (including overnight test runs), pick one of the aircraft's
   **pre-built missions** and **fly it fully end-to-end through Joker** to its real
   mission exit criteria. Mocks, unit suites, partial telemetry probes, or single-command
   readback checks are diagnostic gates only and never count as an aircraft pass.
3. **Small Incremental Changes:** Deliver and live-verify small, focused increments
   between playtest sessions rather than long multi-hour unverified batches.
