# DCS chat UI references

Research date: 2026-11-24. Scope: chat on a monitor with TrackIR; no Touch Portal or
TX16S dependency. This study reviews upstream documentation and source, not live
compatibility on the owner's DCS build. Linked branches and wiki pages can change.

## Existing mods

| Reference | Evidence | Application to our chat |
| --- | --- | --- |
| [DCS Scratchpad](https://github.com/rkusa/dcs-scratchpad) | Movable/resizable in-game text panel; installs by copying Scripts into Saved Games. Configurable shortcut; Escape releases text focus while retaining the panel. | Closest reference for a small native chat panel and explicit typing mode. Our Escape will hide the panel as well. |
| [SRS overlay settings](https://github.com/ciribob/DCS-SimpleRadioStandalone/wiki/Settings-%28WIP%29) | Documents overlay position reset and an Auto Refocus DCS option, with an approximately two-second delay after the pointer leaves the overlay. The page is marked WIP and was edited in 2022. | External overlays are a viable comparison, but focus return is a real design concern. Our target is immediate release on Escape or clicking outside; verify behavior rather than assume parity with current SRS. |
| [DCS Olympus](https://github.com/Pax1601/DCSOlympus/wiki) | A browser-based interface for a live game master; installation includes a manager and autoexec configuration. | Useful reference for separating an interface from a DCS backend, but its mission-control scope and installation requirements are broader than our chat needs. Browser UI alone does not establish a minimal integration. |

### Scratchpad implementation evidence

The [upstream hook](https://raw.githubusercontent.com/rkusa/dcs-scratchpad/main/Scripts/Hooks/scratchpad-hook.lua)
loads `DialogLoader`, `dxgui`, and `Input`, creates a dialog from a Saved Games
`.dlg` file, and handles focus callbacks. It releases keyboard input on blur and
hides on simulation stop. The hide implementation has a specific workaround for
window lifetime. These details make it a useful engineering reference while also
showing that native UI has lifecycle quirks. They do not establish a stable public
API contract. Review the installed build's UI facilities before implementation;
use original layouts and preserve any attribution required if reusing upstream code.

## Our working definition of non-invasive

This is a project acceptance boundary, not an ED certification or a blanket claim
about the referenced mods.

- **Installation:** app-owned additions under Saved Games, tracked by a reversible
  installer. No game-install edits, binary patches, injected DLLs, memory scraping,
  or mission sandbox changes. Preserve other hooks and exports.
- **Attention:** hidden initially; compact and repositionable when open. Replies
  never reopen the panel or take focus. Avoid obscuring instruments and menus.
- **Input:** explicit composing mode; typed text must not trigger cockpit bindings.
  Submit retains typing focus for follow-up messages; Escape hides and releases input. Hidden/passive
  states must not capture flight keyboard input. Mouse behavior inside and outside
  the panel must be tested; transparency does not imply click-through.
- **Runtime:** bounded work in GUI callbacks; agent/network work lives in Python.
  A disconnected backend must not freeze DCS or prevent Escape/click-outside from releasing input. Text is data,
  never executable Lua. Session changes invalidate pending action requests.
- **Capability:** UI placement grants no additional aircraft authority. Keep existing
  DCS-BIOS routing, allowlisted actions, live opt-in, and unavailable-state reporting.
  Respect server export restrictions. Do not claim multiplayer integrity-check
  compatibility without testing the specific build and server configuration.

## Recommended first slice

Inference from these references: test a native GUI-hook panel first. It fits our
existing Saved Games bridge and avoids introducing a second foreground application
just for typing. Retain an external overlay as a fallback if the native APIs fail
the input/lifecycle checks. Neither approach is accepted solely by this research.

1. Implement an isolated local-echo prototype with transcript, one text input,
   configurable open shortcut, submit and dismiss. No model or cockpit actions yet.
2. Test hidden, passive transcript and composing modes in single-player. Verify
   typing isolation, active controllers, TrackIR, mouse look/cockpit clicks, held
   modifiers, repeated open/close, pause, mission stop/reload and backend loss.
3. Add a bounded local request/reply channel with request and session identities.
   Show pending, failed and unavailable states distinctly; cap message/history size.
4. Connect read-only status/capability requests, then existing supported actions.
   Treat F-14 selected-contact/lock support as a separate capability investigation,
   not a prerequisite for proving chat works.

Record DCS build, display mode, aircraft, active input devices, other installed hooks,
focus recovery, frame-time observations and uninstall results. Mock tests establish
logic only; live flight evidence is required for the non-invasive behavior claim.

## Local command routing (2026-11-24)

[Needle](https://cactuscompute.com/needle) is a candidate for structured command
recognition, rather than the conversational assistant itself. Its current
[Python reference](https://cactuscompute.com/blog/needle-python-docs) documents
`Cactus.complete()` returning proposed function calls, suppressed calls, confidence
and grounding information. `run()` executes callbacks, so our adapter uses
`complete()` only. Tuned models may omit confidence. An empty result is not a
conversational answer. Engine/model downloads occur on first use.

The MVP keeps local results as proposals, uses a narrow landing-gear schema and
conservative phrase grounding, and sends other requests to the configured relay
or cloud backend. This is deliberately not an accepted cockpit-command executor
or a benchmark of Needle's DCS accuracy. Future evaluation must include negation,
questions, conditionals, mixed requests, aircraft mismatch, and interrupted sessions.

Cloud chat uses OpenRouter's documented
[chat completion endpoint](https://learn.openrouter.ai/courses/first-request/make-a-request).
The default [free router](https://openrouter.ai/openrouter/free) selects among available
free models; it is unsuitable as a fixed-model benchmark. Use a specific model ID
when measuring consistency. API credentials are session-only and separate from
saved messages/settings. Cloud replies are text, never an authorization to execute
Lua or cockpit commands.
