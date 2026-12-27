# Command routing and shared DCS text interface

Current direction, 2026-11-25: [product-scope.md](product-scope.md) defines the
product and supersedes the earlier deterministic-first/chat-only adoption plan.
Joker is a DCS text CLI surfaced in its chat window; a small LLM translates natural
language into catalogue-backed commands. Explicit slash commands, prompted arguments,
terminal clients and MCP tools use the same command and observation service.
Mission-level agents may plan and act using that interface. CLI-only takeoff/landing
and an agent-driven simulated drone engagement are acceptance targets, not completed
capabilities. See [the backlog](https://github.com/range-et/joker_2/issues/50).

Earlier implementation slices and their test counts are retained below as history.
They do not supersede this contract or establish current end-to-end acceptance.

The Needle (Cactus) interpreter and the deterministic phrase route have since been
removed. Current settings are `catalogue` or `relay` routing with an optional local
`lfm` interpreter; see [chat.md](chat.md#routing-and-language-models). Sections below
that mention Needle, deterministic routing or `needle_commands.py` are history.

## Decision

Keep `dcsctl`, the desktop/native chat interfaces, strict intent models, installed
aircraft catalogues, and existing execution adapters. The small local interpreter
(currently LFM2.5-1.2B via llama.cpp) maps natural language to typed requests; a
configured OpenRouter model can handle escalation and mission-level decisions.
Needle has been removed. Separate language interpretation from command
discovery, dialogue, observations and checked execution. Explicit syntax is parsed
directly; adding a phrase dictionary is not the strategy for expanding NLP coverage.

The current acceptance record documents both failed user interactions and a small
successful offline Needle replay. It does not establish that Needle is universally
broken, or that another model will improve recognition. Separate recognition,
retrieval, dialogue, and unavailable aircraft capabilities when diagnosing failures.

## What to take

| Spec idea | Adaptation for this repository |
| --- | --- |
| Direct text commands | Parse explicit slash commands and prompted options deterministically; use the small LLM for varied natural language. Both produce typed requests to the same dispatcher. |
| Airframe-scoped tools | Keep installed catalogue discovery and bounded candidate selection. Include seat/capability context where available. Twelve tools is a prompt-size choice, not an aircraft capability limit. |
| Strict validation | Preserve strict intent schemas, installed interface/bounds checks, command permissions, cancellation, and original session checks at execution. A schema-valid proposal is not proof of correct meaning. |
| Model escalation | Use a provider-independent interpretation result: proposal, clarification, no match, or failure. Allow cloud interpretation without first running Needle. |
| Stable prompt prefix | Keep instructions and stable semantic schemas separate from changing context. Retrieved catalogue tools may change between requests; do not promise prefix-cache reuse or fixed latency. |
| Structured traces | Record route, provider/model, elapsed time, selected candidates, validated proposal, clarification/failure reason, and separate execution/verification results. |
| Alias cache | Later add explicit, user-approved aliases for context-independent requests. Revalidate each hit against current capabilities and permissions. |
| Replay tests | Evaluate complete conversations and incorrect-action rates as well as valid JSON and test coverage. |

## What to change or defer

- MCP is active scope and exposes the shared command/observation service. Keep
  `native_commands`, `catalog_actions`, and existing BIOS/runtime adapters as transport
  owners; a FastMCP adapter does not require a package migration or replacement bridge.
- Do not assume generic throttle, autopilot, radio, or master-arm support. Resolve
  actual installed interfaces. In particular, the current FC3 throttle path uses
  the reviewed native axis; a generic BIOS `THROTTLE_POS` is not a substitute.
- Do not define military power as 85%, silently clamp an invalid requested value,
  or convert an ambiguous request into maximum power. Reject unsupported ranges or
  clarify intent. On/off must not silently become toggle.
- Do not replace unknown telemetry with `False` or zero. Preserve unavailable,
  stale, and observed states, provenance, and session identity.
- Do not add Lark until the supported grammar warrants it. A small, full-utterance
  parser can use the existing normalization and strict intent models. Number-word
  parsing must be field-specific; radio identifiers and frequencies are ambiguous
  when normalized indiscriminately.
- Do not auto-promote successful cloud calls into executable aliases. A sent command
  or lack of correction does not establish correct interpretation. Frecency may
  rank suggestions; it must not authorize execution.
- Defer SFT, DPO, LoRA, GGUF export, and model fine-tuning. LFM2.5 is now an optional interpreter selected by the owner; establish a
  representative labelled replay set and a measured need for a local model.
- Keep existing coverage, typing, lint, and reviewed mutation gates. Do not replace
  them with the supplied blanket 85% mutation threshold or unmeasured latency claims.

## Target flow

1. Discover fresh aircraft/session context and installed commands/observations.
2. Resolve a pending option/value prompt within its originating chat and session,
   or parse an explicit slash/typed command directly.
3. Interpret natural language with the configured small local LLM, grounded in
   discovered capabilities; escalate unresolved meaning to configured cloud or clarify.
4. Route state questions to observation tools and help to catalogue/knowledge answers.
   A mission agent repeatedly observes, decides and invokes the same public tools.
5. Validate requested semantics and arguments, resolve ambiguity, and recheck current
   permissions/session/capability before dispatch. Clear ordinary actions do not need
   blanket confirmation. Procedures require implemented control and observation support.
6. Return structured and readable results distinguishing proposed, sent and verified;
   retain request-linked feedback and telemetry for subsequent decisions and replay.

Reviewed aliases remain deferred until replay demonstrates a need. A valid local or
cloud tool call still needs semantic review; switching providers cannot establish it.

Questions, negation, conditionals, and compound requests must not become a supported
command merely because they contain a recognized phrase. Parser misses must retain
the original utterance for interpretation. Unsupported or ambiguous semantics cannot
be turned into an executable result merely by trying another provider.

## Historical selective-adoption slices and acceptance

The four slices below record the earlier plan and its implementation evidence.
Current priorities and feature closure criteria are in issue #50 and
[product-scope.md](product-scope.md). In particular, do not extend slice 2 into a
manual phrasebook, defer MCP again, or infer mission success from these checks.

### 1. Decouple routing from Needle

Move shared intent types, tool descriptions, clarification, and dispatch ownership
out of `needle_commands.py` into provider-neutral modules, preserving the core versus
adapter boundary. Update imports in `cloud_commands.py` and `command_dialogue.py`.
Separate command routing from provider choice in settings, `chat_backend.respond`,
and dialogue handling; migrate existing saved settings explicitly. Keep relay mode
and command permissions intact. Preserve Needle as an optional compatibility path
during migration rather than deleting working catalogue and dialogue behavior.

Acceptance: with Cactus absent, deterministic commands, existing named confirmations,
and mocked cloud command interpretation all work. Provider errors, cancellation,
changed aircraft/session, and disabled permissions send nothing. Check cloud routing
does not depend on `router == "needle"` and shared dispatch makes no model calls.

### 2. Cover common phrases deterministically

Return existing `Lights`, `Throttle`, `Airbrake`, `Flaps`, `Gear`, and `Browse`
intents for a bounded vocabulary: gear up/down, explicit light group and state,
idle/full throttle, airbrake extend/retract, and flaps up/landing. Do not add numeric
throttle, radio, or autopilot execution until their mappings and units are verified.
Keep ambiguity handling for bare lights, afterburner, and toggle-only controls.

Acceptance: recognized requests make zero model calls; complete-utterance tests cover
punctuation, supported synonyms, negation, questions, partial matches, and compound
commands. Replay `navigation lights on -> yes` and `afterburner -> yes` through the
existing review rules, and test cancellation, expiry, repeated yes, and chat isolation.

### 3. Measure the remaining gap

Build on `history/needle-dialogue-replay.json` with labelled expected intent, candidate control,
clarification, and execution eligibility. Include F-15C, P-51D, F-14 pilot/RIO,
unsupported requests, and unrelated questions. Compare deterministic-only,
deterministic plus cloud, and optional local providers using the same intercepted
executors. Record wrong-action proposals, unnecessary clarifications, completion
rate, fallback rate, cold/warm latency, and local resource use.

Trace storage must be bounded and configurable, exclude credentials, and identify
request/chat/session and catalogue revision. Preserve corrections as linked events;
never infer a training preference solely from a subsequent command within 15 seconds.
Keep execution success distinct from observed effect and user-confirmed meaning.

Acceptance: reproducible offline comparisons and an explicit failure list precede
local-model selection. Mocked execution remains separate from live DCS validation.
Only then choose whether a local endpoint and its additional runtime are worthwhile.

### 4. Add aliases only if repetition justifies them

Use the existing SQLite storage infrastructure where practical. Key reviewed aliases
by normalized utterance, aircraft variant, relevant seat, and capability/catalogue
revision. Store semantic intent, not raw wire commands or permission decisions.
Invalidate on correction or changed definitions. Do not cache contextual references,
relative requests, pending confirmations, or state-dependent resolutions. No generic
fallback may bypass aircraft support checks.

Acceptance: stale mappings, changed permissions, changed sessions, and cross-aircraft
or seat lookups cannot dispatch; correction invalidates the mapping immediately.

## Aircraft module resolution

The shared dispatcher now resolves aircraft through a central FC3/P-51/F-14 module
registry, then maps semantic intents into that aircraft's installed catalogue.
F-15C is an FC3 member. Unknown aircraft fail closed; changing aircraft between
requests selects a new catalogue, while a change during execution still rejects
the original session. The documented full/idle throttle axis is shared across the
registered modules. Unavailable cockpit-device bindings remain unavailable.

Settings now has one cockpit-command permission and a separate execution-debug
display option. Debug output cannot disable checks. Legacy split permissions remain
readable without broadening access. Aircraft/module status is read from fresh bridge
telemetry; no seat detection is claimed.

Module regression verification: 1,271 tests pass with 100% measured statement and
branch coverage (4,008 statements / 1,492 branches). Ruff, strict mypy and package
builds pass; all 29 natural/module and 15 catalogue/dialogue selected mutants are
killed. No live cockpit action was sent.

## Subsequent local model swap

LFM2.5-1.2B-Instruct Q4_K_M is now available as `local_interpreter=lfm` through
llama.cpp on loopback port 8001. The full Windows suite passes 1,220 tests at
100% measured coverage (3,915 statements / 1,476 branches); Ruff, strict mypy,
and wheel/sdist builds pass. All 26 selected natural/routing/LFM mutations were killed,
with no survivors, timeouts, or errors. Deterministic recognition remains first; LFM failure
or non-tool output uses the existing cloud/clarification path. Legacy Needle remains
selectable. See [LFM setup and real-model limitations](chat.md#running-lfm-locally).

## Verification of the first implementation slice

2026-11-25: 1,199 Windows tests passed with 100% measured statement and branch
coverage (3,881 statements / 1,470 branches). Ruff lint and formatting, strict mypy,
and wheel/sdist builds passed. The focused mutation runs killed all 22 natural
command/routing mutants and all 15 catalogue/dialogue mutants, with no survivors,
timeouts, or errors. Four new mutations exercise deterministic-first recognition,
optional-provider selection, settings revalidation, and cloud retrieval without Cactus.
These are selected regression checks, not exhaustive mutation coverage.

End-to-end tests use persisted chat settings, fixture simulator status, real routing
and dialogue, and intercepted final executors. Cloud responses and local inference
are mocked. No simulator command was sent and no live flight acceptance is claimed.

## Evidence at planning time

- `src/dcsctl/adapters/chat_backend.py`: deterministic catalogue path precedes
  interpretation, but natural command fallback is enabled through Needle mode.
- `src/dcsctl/adapters/command_dialogue.py`: pending dialogue is tied to Needle mode.
- `src/dcsctl/adapters/needle_commands.py`: shared semantics and execution currently
  live alongside the optional Cactus interpreter.
- `src/dcsctl/adapters/cloud_commands.py`: contextual cloud interpretation already
  exists and imports shared schemas from the Needle adapter.
- [Catalogue/dialogue acceptance](catalogue-dialogue-acceptance.md): known user
  failures, limited successful model checks, and remaining live acceptance boundary.
