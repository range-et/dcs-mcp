# Desk Flight & Hardware Acceptance Playbook (TX16S + TrackIR 5)

Prepared from your actual local profiles on disk:
- **Radiomaster TX16S (`{BB74DAE0-B917-11f1-8001-444553540000}`):** `Saved Games\DCS\Config\Input\{F-15C, FA-18C_hornet, F-14B, P-51D}`
  - **Axes (RC Mode 2):** `JOY_Y` (inv) = Pitch, `JOY_RX` = Roll, `JOY_X` = Rudder, `JOY_Z` (inv) = Thrust, `JOY_SLIDER2` = Zoom View, `JOY_RZ` (Hornet) = Radar Elevation
  - **Shared Buttons:** `BTN1/2` = Gear Up/Down, `BTN3` = Wheel Brake, `BTN4/5/6` = Flaps Full/Half/Auto(Up), `BTN7/8` = Gun Trigger / Weapon Release, `BTN9/10/11` = Modes / NWS, `BTN12/13/14` = Sidewinder / AMRAAM (Change Weapon) / Gun, `BTN17` = Autopilot/NWS Disengage, `BTN21/22/23` (Hornet) = Speedbrake Extend/Off/Retract, `BTN24/25` = Comm 1 / Menu
- **TrackIR 5 (`%APPDATA%\NaturalPoint\TrackIR 5\Settings.xml` → `ExclusiveProfile = DCS.xml`):**
  - **Center:** `F1` (`Trap=0` pass-through — centers head tracking AND switches DCS to `F1` Cockpit View)
  - **Pause:** `F9` (`Trap=1` — TrackIR swallows bare `F9`, blocking DCS `F9` Ship View while TrackIR runs; `RCtrl+F9` Catapult Camera still passes through)
  - **Precision:** `F7` (`Trap=1` — TrackIR swallows bare `F7`, blocking DCS `F7` Ground Unit View while TrackIR runs)
- **Joker Native Cockpit Chat Shortcut:** `Ctrl+Alt+J` (`Esc` returns flight controls immediately)

---

## Pre-Flight Launch Sequence (2 min)

1. Plug in **Radiomaster TX16S** (USB Joystick mode) and start **TrackIR 5** (confirm green status LEDs and `DCS` profile active).
2. Start Joker desktop companion (or MCP client):
   ```powershell
   .\.venv\Scripts\dcs-chat.exe
   ```
   - Open **Settings**: verify **OpenRouter API Key** shows saved/configured, **Enable cockpit commands** is checked, and `Saved Games\DCS` path is set.
3. Launch **DCS World** (hooks `dcsctl-hook.lua` and `dcsctl-chat-hook.lua` are already installed in `Saved Games\DCS\Scripts\Hooks\`).

---

## Test Suite (Ordered from Quick Checks to Full Sortie)

### Test 1 — TrackIR 5 + Native Chat Focus Coexistence (`#16`, `#54`, `#58`)
Load **F-15C** or **F/A-18C Hornet** Instant Action → *Free Flight* (or *Cold and Dark*).
1. Look around with **TrackIR** and press **`F1`** to verify head-tracking re-centers cleanly in cockpit view.
2. Press **`Ctrl+Alt+J`** to open the in-game **Joker 2** window:
   - Confirm banner turns amber: `TYPING | Flight keys blocked | Esc to fly`.
   - Move your head + gently move TX16S stick (`JOY_RX`/`JOY_Y`): **TrackIR head-tracking and TX16S physical axes must stay live** while keyboard flight keys (`G`, `F`, `M`, `1`) do **not** actuate cockpit switches while typing.
3. Type `/fl` in the chat box (do not press Enter):
   - Confirm grey autocomplete hint appears (`[Tab]`), press **`Tab`** to accept, and confirm **Tab only fills the box and never executes**.
4. Run `/trackir` in chat:
   - Confirm Joker reports `TrackIR (DCS.xml)` with `Center=F1 (pass)`, `Pause=F9 (trap)`, `Precision=F7 (trap)` and flags `F9` Ship View / `F7` Ground Unit View without falsely flagging TrackIR head-tracking axes.
5. Press **`Esc`**: confirm window hides, banner returns to flight mode, and keyboard keys work in-cockpit again.

### Test 2 — Semantic Safety Guard & Honest Grounding (`#44`, `#52`, `#59`)
While airborne in **F-15C** (or **F/A-18C**):
1. **Wrong-mode rejection (`#52`):** Send `flaps copmbat` → confirm **zero flap movement** and an explanation that combat flaps aren't a valid control on that airframe.
2. **Negation & question safety (`#52`):** Send `do not lower the gear` and `are my flaps up?` → confirm **zero gear/flap actuation**.
3. **Live telemetry grounding (`#44`):** Send `whats my fuel level?` → confirm Joker reads live DCS-BIOS telemetry (or explicitly states unavailable if DCS-BIOS isn't exporting) rather than guessing a textbook fuel number.
4. **Typed throttle percentage & toggle readback (`#57`, `#59`):**
   - Disconnect/center physical throttle jitter briefly (or pause TX16S `JOY_Z` movement) and send `/throttle both 70%` → confirm power advances to 70% travel (`-0.4` on inverted DCS axis). Move TX16S `JOY_Z` slightly afterward to verify physical throttle smoothly retakes authority.
   - Send `nav lights on` → confirm lights actuate and reply includes physical keybind hint + toggle note where applicable.

### Test 3 — Chuck's Guide F/A-18C Hornet Workflow + TX16S Trial (`#49`, `#55`, `#57`)
Load **F/A-18C Hornet** (*Cold Start*, *Supercarrier Case I*, or *BVR 1v1*):
1. **1-Hop Workflow + Custom TX16S Hydration:**
   - Type `/workflow f18 cold_start` or `/workflow f18 carrier_launch` for instant zero-latency checklist + bindings.
   - Ask in natural language: `help me lock an enemy and fire an AMRAAM in the hornet` → confirm Joker answers in **1 tool hop** citing your actual TX16S binds:
     - Master Arm: `M` | A/A Mode: `1` or `TX16S: JOY_BTN10`
     - Select AMRAAM / Sidewinder / Gun: `JOY_BTN13` / `JOY_BTN12` / `JOY_BTN14`
     - Radar Elevation: `TX16S: JOY_RZ` | TDC Depress: `Enter` (1x LTWS, 2x STT) | Helmet HACQ: `RAlt+;`
     - Fire Weapon / Gun / Undesignate: `JOY_BTN8` / `JOY_BTN7` / `JOY_BTN11`
2. **Mixed Cockpit Execution:** Let Joker set cockpit preparation switches (`gear up`, `flap switch half`, `master arm`) while you fly head-up with **TrackIR + TX16S**.

### Test 4 — In-Flight Pilot Feedback & Post-Sortie Debrief (`#60`, `#43`)
1. After any command that works cleanly, send:
   ```text
   /feedback worked smooth in cockpit
   ```
2. If anything behaves unexpectedly during the flight, immediately tag it in-cockpit without pausing to debug:
   ```text
   /feedback wrong <short note of what happened>
   ```
3. After landing / parking, send:
   ```text
   /debrief
   ```
   Copy or save the `/debrief` output — it links exact request IDs, aircraft/session identity, routes, outcomes, and your in-flight verdicts (with API keys automatically redacted) so we can close out the remaining `status: needs acceptance` GitHub issues (`#37`, `#44`, `#51`–`#60`).
