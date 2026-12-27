# Joker text CLI and chat interface

The [product scope and acceptance contract](product-scope.md) defines Joker as a
DCS text CLI surfaced in this window. A small LLM translates natural language to
installed commands; slash commands provide direct access and prompted arguments.
Humans and mission agents share observations and checked execution through the
window, terminal and MCP. CLI-only takeoff/landing and an agent-driven simulated
drone engagement are acceptance goals, not current completion claims.

The current [sortie testing roadmap](https://github.com/range-et/joker_2/issues/50)
tracks chat acceptance and test recording, BIOS verification, language/value handling,
then FC3, P-51 and F-14 pilot/RIO/Jester sorties. Accepted cases become shared regression
tests; live behavior, actual-model inference and mocked test results remain separate.

Run from the project directory with Python 3.12+ and Tk available:

```powershell
uv sync
uv run joker2 up
```

`joker2 up` reports each setup check, installs or updates the Joker bridge and
native panel hooks in a profile with DCS-BIOS while DCS is closed, starts the local model when local interpreter
`lfm` is selected, then opens the window. It never changes hooks while DCS is running
or when it cannot tell. `--check` reports only and exits 1 when something needs
fixing; `--dcs-dir` overrides the profile saved in Settings. `uv run joker2 open`
opens the window without any checks.

The desktop companion has a transcript, saved chat list, new/delete chat controls,
and Settings. Enter submits; Escape minimizes. Replies never reopen or focus it.
The input retains focus after Send so you can compose the next message immediately.
`dcs-chat` remains an equivalent launcher; existing histories and profile paths are retained.
This is an independent desktop window, not a click-through overlay. Native DCS
input isolation still needs the live acceptance checks in `ui-references.md`.

## Native panel

`joker2 up` installs the panel for you. To install it on its own, close DCS and use
your actual Saved Games profile:

```powershell
uv run joker2 native-install --dcs-dir "$env:USERPROFILE\Saved Games\DCS"
uv run joker2 open --dcs-dir "$env:USERPROFILE\Saved Games\DCS"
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
uv run joker2 native-uninstall --dcs-dir "$env:USERPROFILE\Saved Games\DCS"
```

The independent journal preserves any previous hook; unrelated hooks and exports
are untouched. Native GUI APIs and coexistence are experimental until tested in
live DCS builds. Desktop smoke tests and mocked Lua tests are not flight evidence.

## Current command/provider direction

Catalogue routing (`router=catalogue`) is the current default for new settings.
Explicit slash commands use installed controls; natural language uses the configured
local LFM interpreter and available cloud escalation through the shared tool service.
Older saved routing settings load as the current routes (see below). Semantic
correctness and provider fallback remain tracked in issues #52/#55/#56.

OpenRouter credentials can come from `OPENROUTER_API_KEY` or the local
`providers.json` configuration saved by Settings. The environment value takes
precedence. Keys must not enter transcripts, diagnostics or tool results. Provider
configuration alone is not proof that an actual-model trial passed.

`/gear` followed by a displayed option and `/gear up` are examples of the intended
shared command workflow. Inline numeric values, completion and readable units have
separate acceptance gates (#53/#54/#59). An exported catalogue is discovery data,
not proof that every entry can be executed or that a training mission can be flown.

The OS `joker2` launcher currently offers setup/window/install/catalogue/relay commands;
it is not yet a complete headless mission-command client. Terminal/MCP parity with
the interactive text CLI and mission/slot entry must be verified before claiming a
CLI-only end-to-end mission pass. See the scope document's exact test definition.

## Routing and language models

Settings has two routes and an optional local model:

- **catalogue (default):** explicit slash commands such as `/gear up` run directly.
  Anything else goes to the assistant, which asks a language model with the installed
  aircraft catalogue as tools. Each tool call passes the same semantic, permission,
  aircraft and session checks as a slash command.
- **relay (not available in the desktop window):** a supervising assistant inspects
  each request and replies through the CLI below. The window offers only catalogue
  and resets a saved `relay` route to catalogue when it opens, so relay requests do
  not reach `joker2 pending` from the window today. When used, requests expire after
  150 seconds, and an absent supervisor is reported as unavailable.
- **Local interpreter `lfm`:** the assistant uses LFM2.5-1.2B-Instruct through a local
  llama.cpp server (see below). If the local server fails or returns no usable answer
  and an OpenRouter key is configured, the request moves to OpenRouter.
- **Local interpreter `none`:** the assistant uses OpenRouter only. Without a key it
  reports that the cloud assistant is not configured and points to the slash commands.

OpenRouter contacts only the fixed HTTPS chat-completions endpoint and refuses
redirects. The default model is `openai/gpt-4.1-mini`; choose another in Settings. Model
availability, rate limits and provider policies are external to this app.

Older settings files keep loading: `deterministic` and `needle` routing load as
`catalogue`, and a `needle` interpreter loads as `none`. No migration enables a
permission or deletes history. Neither changing the provider nor recognizing a phrase
grants permission to execute; enable cockpit commands in Settings when desired.

Shared semantic intents cover lights, throttle, gear, airbrake, flaps and browsing.
The installed native/axis, writable BIOS and Jester catalogue remains available.
Questions use conversation; negations and conditional command requests cannot execute
through the semantic route. Multiple mutating model tool calls are rejected. No model
may supply arbitrary Lua or unregistered control identities. Execution rechecks
aircraft, original session, installed interfaces, bounds, and permissions. Changed
settings between interpretation and review require a fresh request. Execution remains
disabled by default.

### Running LFM locally

Select catalogue routing and local interpreter `lfm`. The app contacts only
`http://127.0.0.1:8001/v1/chat/completions`, requests model alias `lfm`, bypasses
HTTP proxies, refuses redirects, and sends no API key. The socket timeout is twelve
seconds (45 seconds for cloud fallback); this is not an end-to-end latency guarantee. Context stays in the user
message and system instructions are static. Retrieved tool lists may change between
requests, so prefix-cache reuse is not guaranteed.

A reference local installation places a compatible `llama.cpp` CUDA runtime and
**LFM2.5-1.2B-Instruct-Q4_K_M.gguf** under `%LOCALAPPDATA%/dcsctl/lfm`.
The server runs as a separate hidden process, bound to loopback; it is not installed
as a Windows service and does not auto-start after reboot. `joker2 up` starts it
when local interpreter `lfm` is selected and nothing listens on port 8001. It uses
the `llama-server.exe` in the last build folder by name and the first `.gguf` model
directly in that LFM folder. To start it by hand from this checkout:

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

A small real-model check on a desktop CUDA GPU proposed the expected gear,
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
automatic-execution threshold. Safety-critical controls use the **Repeat-Call Safety
Guard** (`Guard: Repeat`, toggleable to `Guard: Eager` in the sidebar and Settings):
single utterances like `eject`, `fox 2`, `pickle`, `jettison`, or `fuel master off`
are refused immediately with zero cockpit mutation and cue the pilot to repeat the
call (`eject, eject, eject` for bailout; `fox 2, fox 2`, `fox 3, fox 3`, `pickle,
pickle`, `magnum, magnum`, `jettison, jettison`, or `fuel master off, fuel master
off` for 2× guarded controls). Slash command disambiguation prompts are chat-local,
expire after two minutes, and recheck the aircraft session, pause state, and
current execution permissions.

Catalogue exposure does not establish model accuracy or live availability. Controls
marked unavailable remain unavailable; read-only outputs are not actions. Some native
cockpit-device bindings are represented through separate BIOS controls; bindings with
no supported adapter are not made executable merely by giving them a tool name.
See [catalogue and dialogue acceptance](catalogue-dialogue-acceptance.md) for counts,
actual-model results and remaining flight checks.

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
aircraft; `joker2 commands --aircraft ... --dcs-dir ... --output ...` saves a full catalogue.

```powershell
uv run joker2 pending
# Inspect JSON request ID, current text and bounded conversation context.
# Write the intended reply as UTF-8 text, then:
uv run joker2 reply REQUEST_ID --file C:\path\reply.txt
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
