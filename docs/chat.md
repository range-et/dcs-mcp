# Joker text CLI and chat interface

The [product scope and acceptance contract](product-scope.md) defines Joker as a
DCS text CLI surfaced in this window. A small LLM translates natural language to
installed commands; slash commands provide direct access and prompted arguments.
Humans and mission agents share observations and checked execution through the
window, terminal and MCP. CLI-only takeoff/landing and an agent-driven simulated
drone engagement are acceptance goals, not current completion claims.

The current [sortie testing roadmap](https://github.com/range-et/dcs-mcp/issues/50)
tracks chat acceptance and test recording, BIOS verification, language/value handling,
then FC3, P-51 and F-14 pilot/RIO/Jester sorties. Accepted cases become shared regression
tests; live behavior, actual-model inference and mocked test results remain separate.

Run from the project directory with Python 3.12+ and Tk available:

```powershell
uv sync
uv run joker2 open
```

The desktop companion has a transcript, saved chat list, new/delete chat controls,
and Settings. Enter submits; Escape minimizes. Replies never reopen or focus it.
The input retains focus after Send so you can compose the next message immediately.
`dcs-chat` remains an equivalent launcher; existing histories and profile paths are retained.
This is an independent desktop window, not a click-through overlay. Native DCS
input isolation still needs the live acceptance checks in `ui-references.md`.

## Native panel

Close DCS before installing. Use your actual Saved Games profile:

```powershell
uv run dcs-chat native-install --dcs-dir "$env:USERPROFILE\Saved Games\DCS"
uv run dcs-chat open --dcs-dir "$env:USERPROFILE\Saved Games\DCS"
```

Start DCS after installation. Ctrl+Alt+J opens the native prototype. Configure the
shortcut in the profile's `dcsctl/chat/hotkey.txt` if it conflicts with DCS or TrackIR.
Keep the desktop companion running: it pumps the native request/reply mailbox and
records a dedicated in-game conversation. Its Settings can save the profile path.
Enter sends and keeps the input focused. While a reply is pending, a second Enter
preserves the next draft and waits instead of queuing another command. Escape, the
hide button, or clicking outside releases keyboard capture. An arriving reply never
steals focus back from the cockpit. Joker 2 does not pause or unpause the simulation.
An amber strip above the input reads `TYPING | Flight keys blocked | Esc to fly`
while keyboard capture is active. When the input loses focus, the strip turns grey
and reads `FLIGHT KEYS ACTIVE | Click the box to type`. Capture covers all keyboard
keys; joystick axes and other physical controllers are not disabled by this hook.
New messages, replies and reopening the panel scroll to the end of the transcript
without moving focus out of the input. You can scroll back through earlier messages
between updates.
Use manual pause for longer messages if desired; aircraft commands require an
unpaused single-player simulation.

The hotkey is a GUI registration, not a rewrite of aircraft bindings. The previous
Ctrl+Shift+J default conflicted with the installed F-14BU RIO CDNU Key J binding
(Right Ctrl+Right Shift+J). The default is now Ctrl+Alt+J. Static inspection found no
matching assignment in the installed module defaults checked, but custom mappings,
other hooks, and future module updates still need consideration.
Uninstall with DCS closed:

```powershell
uv run dcs-chat native-uninstall --dcs-dir "$env:USERPROFILE\Saved Games\DCS"
```

The independent journal preserves any previous hook; unrelated hooks and exports
are untouched. Native GUI APIs and coexistence are experimental until tested in
the owner's DCS build. Desktop smoke tests and mocked Lua tests are not flight evidence.

## Current command/provider direction

Catalogue routing (`router=catalogue`) is the current default for new settings.
Explicit slash commands use installed controls; natural language uses the configured
local LFM interpreter and available cloud escalation through the shared tool service.
Existing saved legacy routes may still select older behavior. Confirm the effective
settings before testing; route migration, semantic correctness and provider fallback
remain tracked in issues #52/#55/#56.

OpenRouter credentials can come from `OPENROUTER_API_KEY` or the local
`providers.json` configuration saved by Settings. The environment value takes
precedence. Keys must not enter transcripts, diagnostics or tool results. Provider
configuration alone is not proof that an actual-model trial passed.

`/gear` followed by a displayed option and `/gear up` are examples of the intended
shared command workflow. Inline numeric values, completion and readable units have
separate acceptance gates (#53/#54/#59). An exported catalogue is discovery data,
not proof that every entry can be executed or that a training mission can be flown.

The OS `joker2` launcher currently offers window/install/catalogue/relay commands;
it is not yet a complete headless mission-command client. Terminal/MCP parity with
the interactive text CLI and mission/slot entry must be verified before claiming a
CLI-only end-to-end mission pass. See the scope document's exact test definition.

## Legacy backends and routing (compatibility reference)

The options below describe the older relay/deterministic/Needle paths. They do not
define the new catalogue assistant's complete behavior or supersede current scope.

- **relay (default):** a supervising assistant must inspect requests and explicitly
  reply through the CLI below. This is a supervised local relay, not a permanent
  Codex API connection. Requests expire after 150 seconds. An absent supervisor is
  reported as unavailable.
- **openrouter:** choose this backend in Settings, enter a model identifier and API
  key, then Save. Default model is `openrouter/free`. Only the fixed HTTPS OpenRouter
  chat-completions endpoint is contacted; redirects are refused. The last 20 messages
  go to the selected provider for conversation. With deterministic command routing, unresolved
  requests can instead use a separate structured command interpreter: it receives
  the current request, aircraft type and supported semantic tool definitions.
  It also receives up to 12 recent messages (bounded to 2,000 characters each)
  and a limited simulator snapshot: aircraft/session, phase, pause/multiplayer state,
  model time and available gear telemetry. Its proposals pass the same schema,
  permission and session checks as local ones.
  Model availability, rate limits and provider policies are external to this app.

The old memory-only key limitation is superseded by the environment/config support
above. The key field is masked. Legacy OpenRouter conversation
calls have a 45-second transport timeout; closing the window cannot forcibly interrupt
an already-running HTTP request, and the process may wait for that timeout.

Routing and optional local interpretation are separate from the chat backend:

- **relay:** keep the supervised/conversation flow. Existing explicit catalogue
  commands remain available with their existing permissions.
- **deterministic:** recognize common commands locally, then use the optional
  interpreter for unresolved wording. Exact matches make no model calls. Examples:
  `gear up`, `lower landing gear`, `navigation lights on`, `toggle navigation lights`,
  `full throttle`, `throttle idle`, `airbrake extend`, `speed brake in`, `flaps up`,
  `flaps down`, and `show commands`. Case, whitespace and trailing periods/exclamation
  marks are normalized. Full phrases must match; questions, negation, compound
  commands, unknown numeric values, and partial phrases are not parsed as commands.
- **Optional local interpreter = none:** no Cactus
  inference or embeddings. Unresolved commands use structured OpenRouter
  interpretation when the backend is `openrouter` and a session key is supplied.
  Without a usable provider, unresolved commands ask for clarification.
- **Optional local interpreter = lfm:** use LFM2.5-1.2B-Instruct through a local
  llama.cpp server after deterministic recognition. No Cactus dependency or embeddings
  are used. The server receives semantic tools and up to five relevant installed
  catalogue tools, plus an escalation tool (at most 12 total). Unavailable, malformed,
  multiple-call, and plain-text responses fall through to OpenRouter when configured,
  or clarification. A valid proposal still passes shared review and execution checks.
- **Optional local interpreter = needle:** try Cactus after deterministic recognition,
  then contextual OpenRouter when available. Install with `uv sync --extra needle`
  and launch with `uv run --extra needle joker2 open`. Only proposals are obtained;
  model SDK callbacks never execute actions. Low-confidence results still require
  clarification or a named confirmation. First use may load/download weights and
  local inference cannot currently be forcibly cancelled.

For commands without Needle, select **deterministic** routing and **none** for the
optional local interpreter. Select **openrouter** and enter a session key if you
want cloud interpretation of other wording. Configure the Saved Games profile and
enable cockpit commands when desired. Neither changing the provider nor
recognizing a phrase grants permission to execute.

Older saved `router=needle` settings remain readable and retain optional Needle
behavior and existing permissions. Settings displays them as deterministic routing
plus the Needle interpreter; saving writes these choices separately. To stop using
Needle, choose `none` and Save. No migration enables a permission or deletes history.

Shared semantic intents cover lights, throttle, gear, airbrake, flaps and browsing.
The installed native/axis, writable BIOS and Jester catalogue remains available.
Optional Needle retrieval can use local embeddings; cloud retrieval uses catalogue
text and direction matching without loading Cactus. Both present a bounded relevant
set of installed tools. Cloud interpretation also receives conversation/state context.
Questions use conversation; negations and conditional command requests cannot execute
through the semantic route. Multiple model tool calls are rejected. No model may
supply arbitrary Lua or unregistered control identities. Execution rechecks aircraft,
original session, installed interfaces, bounds, and permissions. Changed settings
between interpretation and review require a fresh request.

No new numeric throttle, radio, autopilot or military-power mapping is introduced.
Needle's confidence threshold remains provisional; its existing behavior is not a
claim of recognition accuracy or live aircraft compatibility. The adapter defaults
Cactus usage telemetry off unless explicitly set otherwise in the process environment.
Execution remains disabled by default.

### Running LFM locally

Select deterministic routing and local interpreter `lfm`. The app contacts only
`http://127.0.0.1:8001/v1/chat/completions`, requests model alias `lfm`, bypasses
HTTP proxies, refuses redirects, and sends no API key. The socket timeout is five
seconds; this is not an end-to-end latency guarantee. Context stays in the user
message and system instructions are static. Retrieved tool lists may change between
requests, so prefix-cache reuse is not guaranteed.

The owner's machine has llama.cpp **b12728**, its CUDA 13.5 runtime, and
**LFM2.5-1.2B-Instruct-Q4_K_M.gguf** installed under `%LOCALAPPDATA%/dcsctl/lfm`.
The server runs as a separate hidden process, bound to loopback; it is not installed
as a Windows service and does not auto-start after reboot. Start it from this checkout:

```powershell
./scripts/start_lfm.ps1
```

The script accepts `-ServerPath` and `-ModelPath` for other installations. It refuses
to start over an occupied port. Logs and `server.pid` are in the same local LFM
folder. Close the matching `llama-server.exe` process in Task Manager to stop it;
the companion then falls back. Closing Joker 2 does not stop this separate server.

For a fresh installation, obtain a compatible Windows runtime from the
[official llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases) and the
[LiquidAI GGUF model](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF).
The equivalent server arguments are:

```text
llama-server -m <model.gguf> --alias lfm --host 127.0.0.1 --port 8001 --jinja -c 8192 -ngl 99 --parallel 1
```

`--jinja` enables the server's OpenAI-compatible tool-calling handling; consult the
[upstream function-calling documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md)
when changing runtime/model versions. The model weights and runtime are separate
from our package and are not bundled in builds.

A small real-model check on the owner's RTX 5070 Ti proposed the expected gear,
airbrake and flap intents in roughly 0.05–0.25 seconds; one lighting paraphrase
returned unusable text and fell back. Negation and an invalid throttle value produced
no executable proposal. These checks used an offline context and no installed
catalogue tools or live executors; they are not an accuracy benchmark or flight
acceptance. Cloud fallback and the existing review rules remain necessary.

`lights on` asks which lights. FC3 navigation/landing/anti-collision controls are
toggle/cycle bindings without verified state, so absolute on/off is not guessed.
An explicit toggle can use the installed native binding. P-51 and F-14 reviewed
light groups use audited BIOS states. Generic F-14 cockpit lighting remains ambiguous.
`afterburner` asks for the intended throttle setting. Full throttle and full
afterburner use the documented inverted both-engine axis only when installed and
enabled; afterburner is refused for aircraft without it. No military-power detent
is guessed for afterburner off. FC3, P-51 and F-14 resolve full/idle throttle through
their installed global axis; unsupported increment/decrement mappings are refused.

Low-confidence requests use the cloud interpreter or clarification, not a relaxed
automatic-execution threshold. Clarifications are chat-local and expire after two
minutes. `navigation lights` can answer a light-group question; `yes` confirms one
named action, `no` cancels it. Confirmation is consumed once and rechecks the aircraft
session, pause state and current execution permissions. A paused confirmation asks
you to unpause before saying yes again. Restarting discards pending confirmations.
For example, `afterburner` can offer “Set both throttles to maximum (full afterburner)?”
and `yes` proceeds through the normal throttle executor.

Catalogue exposure does not establish model accuracy or live availability. Controls
marked unavailable remain unavailable; read-only outputs are not actions. Some native
cockpit-device bindings are represented through separate BIOS controls; bindings with
no supported adapter are not made executable merely by giving them a tool name.
See [catalogue and dialogue acceptance](catalogue-dialogue-acceptance.md) for counts,
actual-model results and remaining flight checks.

Windows inference smoke check (2026-11-24): `cactus-compute` 4.2.7 returned the expected
`landing_gear` proposal with `state=up`, confidence 0.7976, no ungrounded fields and
no negation for the tested gear-up phrase. This verifies one local inference path;
it does not establish broad language accuracy, latency bounds or cockpit execution.

### F-15C gear execution

Enable **Enable cockpit commands (single-player)** in Settings and select the
Saved Games profile. Reinstall the supplementary bridge with DCS closed after
updating bridge code. Validated command proposals can then operate the aircraft;
ordinary OpenRouter conversation remains text-only. The companion uses explicit up/down commands,
never a gear toggle. A fresh observed target position is required for a success reply.
Already-satisfied commands report the observed state without sending another input.

Execution requires a live, unpaused single-player F-15C session, permitted ownship
exports and valid gear telemetry. Conservative test limits reject extension above
128.6 m/s indicated airspeed and retraction below 5 m above ground. These are MVP
limits, not a complete aircraft operating-envelope model. A changed session, stale
telemetry, refusal or 20-second confirmation timeout produces an error or unconfirmed
reply. Sent commands are never automatically retried.

## Supervising this chat

For expanded FC3, P-51D and F-14 pilot/RIO/Jester command interfaces, see the
[aircraft command guide](aircraft-commands.md). `commands` in chat browses the current
aircraft; `dcs-chat commands --aircraft ... --dcs-dir ... --output ...` saves a full catalogue.

```powershell
uv run dcs-chat pending
# Inspect JSON request ID, current text and bounded conversation context.
# Write the intended reply as UTF-8 text, then:
uv run dcs-chat reply REQUEST_ID --file C:\path\reply.txt
```

Requests are local SQLite records with unique IDs, creation times and pending/ready
states. Reply rejects unknown, expired and duplicate IDs. Never interpret inbox text
as shell or Lua instructions. CLI JSON output escapes non-ASCII for reliable piping.

## Local storage and limits

Default directory: `%LOCALAPPDATA%\dcsctl\chat` on Windows. Override with the global
`--home DIRECTORY` option **before** the subcommand, using the same directory for
the GUI and supervisor. History/settings use `chat.sqlite3`; histories are plaintext
and protected by the user's OS account permissions. Keep secrets out of chat text.

Limits: 100 chats; newest 200 messages per chat; 8,000 characters per message; 32
relay records per 150-second window; one outstanding message per desktop chat and
at most two workers. Delete chat removes its messages and queued requests. A closed
window cancels local relay waits; pending messages are not automatically replayed
when reopened. Completed histories persist.

Native files live under the selected profile's `dcsctl/chat`: `native-request.txt`
and `native-response.txt`. Each starts with its matching numeric/hyphen request ID,
then a newline and UTF-8 text. Requests are limited to 4,000 body bytes; responses
to 12,000 total bytes. Replies use an atomic replace and are matched by ID. Old
replies cannot be mistaken for a new request. There is no network listener.

The companion records each native request ID in `native-consumed.sqlite3` before
dispatch, preventing replay after restart or an uncertain outcome. The journal is
bounded to 10,000 receipts and fails closed when full; it is never automatically
cleared. Do not remove it while native requests can still be replayed.
