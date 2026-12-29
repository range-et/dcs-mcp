# Current DCS/Joker scope

Read `docs/product-scope.md` before planning or changing Joker behavior. It records
the owner's 2026-11-25 scope update and supersedes conflicting historical scope in
older docs, issue bodies and chat summaries. Follow later explicit user direction.

Latest implementation target: unattended OpenRouter-directed cold start, takeoff
and waypoint flight, including mission startup and shutdown without a controller.
Do not hardcode aircraft action sequences. Procedure instructions may be supplied
as text in the model prompt; the model chooses actions from telemetry and tools.

One F-15C cold-on-runway, stepped-simulation waypoint run passed on 2026-11-25.
Read `docs/mission-acceptance-2026-11-25.md` for evidence and limits before claiming
more: taxi, landing, real-time flight, repeatability and combat are still unverified.

Joker is a DCS text CLI surfaced through its chat window. A small LLM maps natural
language to installed typed commands; humans and mission agents share the command,
telemetry and execution service through chat, terminal and MCP. Do not replace NLP
with an exhaustive hand-written phrase dictionary or treat MCP as deferred.

Acceptance includes CLI-only takeoff/landing training missions and an upper-end
LLM-agent trial entering the owner's combat mission, observing telemetry, deciding
actions and shooting down a simulated drone. Autonomous flight and simulated weapon
release are in scope; broader mission acceptance beyond the run above remains open.
Record exact fixtures,
manual interventions and observed outcomes as defined in the scope document.

Use issue #50's feature backlog and required acceptance evidence. Consolidate each
feature and its feedback before moving on; distinguish implemented, tested with
mocks, tested with actual models, and accepted in DCS. Preserve existing work and
historical evidence without presenting superseded scope as current requirements.

# Owner Testing & Incremental Delivery Rules (2026-12-28)

- **ZERO REGEX FOR SPEECH / NATURAL-LANGUAGE INTENT ROUTING (HARD RULE):**
  **NEVER** use regexes, hardcoded English phrase tables, synonym lists, or Whisper
  homophone dictionaries (`bandit|banded|bandied|bandaids`, `match_local_shortcut`,
  `_OPS_OR_COMPLEX_RE`, etc.) to parse, classify, or route pilot speech or natural
  language. Natural-language understanding and intent-to-tool selection belong to
  the LLM (local LLM with real tool definitions + `escalate` to frontier/cloud LLM),
  never to brittle Python regexes. Deterministic code is strictly for structured
  simulator telemetry/categories, math/physics, bounded control workflows, and
  execution safety invariants.
- **Pre-Built Mission End-to-End Pass Gate (including overnight tests):** To test or
  mark an aircraft as passing in Joker, you **must** pick one of that aircraft's
  **pre-built missions** and **fly it fully end-to-end through Joker** to mission
  completion. Unit tests, mocks, synthetic probes, or "command sent / DCS-BIOS saw it"
  checks do **not** pass an aircraft.
- **Small Incremental Changes Only:** Ship and live-verify small, focused changes
  with rapid user playtest check-ins instead of running multi-hour unverified coding
  batches.

# Slate v3 Stub -> Forge Workflow

All non-`library` Python modules under `src/dcsctl/` are compiled from Slate v3
nodes under `slate/nodes/` using the vendored `slate-tool/` submodule (`slate/slate.json`).

- **Never hand-write full implementations directly into `src/dcsctl/`** for
  Slate-managed modules, and **do not bypass Slate's LLM offload** by hand-writing
  routine node bodies in JSON when forging new nodes.
- **Architect with stubs, forge with Qwen:** Author typed stubs (`...` / `pass`),
  `intent`, `contract`, `uses`, and blind `check` / `cases` in `slate/nodes/`,
  then run Slate's batch forge (`slate-tool/vscode-extension/out/batch_forge.js`)
  against the model configured in `slate/slate.json` (`qwen/qwen3-coder-next` via
  `OPENROUTER_API_KEY`) to generate and unit-verify the implementations.
- **Compile and gate every change:**
  1. `node slate-tool/scripts/compile-slate.js . src`
  2. `node slate-tool/vscode-extension/out/cli/slate_verify_ci.js --workspace .`
  3. `uv run ruff format --check .`, `uv run ruff check src tests`, `uv run mypy`,
     and `uv run pytest` (100% branch coverage).
