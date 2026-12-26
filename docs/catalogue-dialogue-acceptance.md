# Catalogue and dialogue acceptance — 2026-11-25

The latest user chat demonstrated a failed interaction: `navigation lights on`
repeatedly produced a generic clarification, and `afterburner` followed by `yes`
lost its context. The prior coverage result did not establish a usable conversation.

## Routing and context

The normal language path is local Needle interpretation, then contextual OpenRouter
interpretation if local recognition is unresolved and a key is available, then the
same validated dispatch boundary. Without a usable API, a valid uncertain proposal
can be offered as one named confirmation. Unknown requests ask for clarification.
No tool callback runs inside either model SDK.

Needle can search all installed native commands/axes, writable BIOS interfaces and
Jester proxies. Retrieval first searches the complete catalogue by control words,
then uses local Needle embeddings and directional ranking; the selected tool set is
bounded to 12. Descriptions remain readable and duplicate names get unique aliases
before retrieval. Read-only BIOS outputs are excluded. Installed unavailable reasons
are retained, not converted into working tools.

OpenRouter receives the current request, up to 12 bounded prior messages, a limited
simulator snapshot, and relevant installed tool schemas. The current request is not
duplicated in history. Tools resolve to registered identities; generated Lua or
arbitrary control IDs cannot enter execution. Permissions and original session
identity are checked again when dispatching or confirming.

## Installed inventory snapshot

Counts are action/interface definitions, not unique physical switches. Some excluded
native cockpit bindings overlap available BIOS actions. These counts are not claims
of live seat availability or model accuracy.

| Aircraft | Total definitions | Available definitions | Marked unavailable |
| --- | ---: | ---: | ---: |
| F-15C | 381 | 363 | 18 |
| A-10A | 365 | 347 | 18 |
| Su-25 / Su-25T | 347 / 362 | 329 / 344 | 18 / 18 |
| Su-27 / Su-33 / J-11A | 375 / 385 / 376 | 357 / 367 / 358 | 18 each |
| MiG-29A / G / S | 356 / 356 / 358 | 338 / 338 / 340 | 18 each |
| P-51D / P-51D-30-NA | 782 each | 574 each | 208 each |
| TF-51D | 743 | 572 | 171 |
| F-14A-135-GR / F-14B | 2,903 each | 1,952 each | 951 each |
| F-14BU | 2,878 | 1,964 | 914 |

All names are unique within each generated inventory. Full local JSON exports are
saved under `%LOCALAPPDATA%/dcsctl/command-catalogues/`; no proprietary module scripts
or API keys are copied into this repository.

## Actual model checks

Used installed Cactus/Needle with actual installed control definitions. Simulator
status was an explicit offline F-15C fixture and final executors were intercepted;
no aircraft command was sent. These are model/routing checks, not flight tests.

| Conversation/request | Observed result |
| --- | --- |
| all lights on → navigation lights → yes | Explained toggle-only control, then selected native navigation-light binding once |
| navigation lights on → yes | Offered explicit toggle, then selected that binding once |
| afterburner → yes | Offered maximum/full afterburner, then selected both-throttle axis value -1 |
| turn on the radar → yes | Named Radar On/Off toggle, then selected its installed binding |
| open the canopy → yes | Named Canopy Open/Close control, then selected its installed binding |
| select air to air mode → yes | Named BVR mode, then selected its installed binding |
| turn on the autopilot → no | Proposed attitude hold; cancellation sent nothing |
| P-51: set radio audio volume to 32000 | Selected RADIO_VOLUME/set_state=32000 |
| F-14B: set RIO ICS volume to 32000 | Selected RIO_ICS_VOL/set_state=32000 |
| F-14B: decrease pilot instrument brightness | Selected PLT_LIGHT_INTENT_INSTRUMENT/fixed_step=DEC, below automatic-execution confidence |

The earlier retrieval implementation incorrectly selected radar zoom and radio-mode
controls for power/volume requests. These failures led to readable tool names, stronger
control-word matching and directional ranking. With the final retrieval, unspecified
P-51/RIO volume increases produce no confident local call rather than selecting a
radio-mode control; these requests need cloud interpretation or a specific value.
This remains a small acceptance set, not exhaustive language recognition.

## Automated and manual boundary

Unit/schema checks cover every newly introduced Python branch, contextual cloud
payloads, invalid arguments, model refusal, catalogue identity, repeated confirmations,
expiry, chat isolation, cancellation, pause/resume and changed sessions/permissions.
The final Windows suite passes **1,161 tests** at **100% statement and branch
coverage** (3,877 statements / 1,466 branches). Ruff, formatting, strict mypy and
wheel/sdist builds pass. Both selected mutation campaigns were rerun against the
final source: **18/18 natural-language guards and 15/15 catalogue/dialogue guards
killed**, with no survivors, timeouts or errors. These are selected campaigns,
not exhaustive mutation coverage of the new system.
The [selected catalogue/dialogue mutation campaign](mutation-review/catalogue-dialogue.md)
records its exact scope and results separately from historical campaigns.

The [offline model replay](history/needle-dialogue-replay.json) preserves the exact prompts,
responses and intercepted dispatches for the conversation examples above.

Cloud HTTP and execution were mocked for automated verification. A live API round
trip and new cockpit effects are deferred to the next flight test. No app or simulator
restart was performed after the user's request to commit for tomorrow.
