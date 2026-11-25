# Aircraft commands

Product requirements and CLI-only mission tests are defined in
[the current scope](product-scope.md). This guide describes implementation and its
limits; catalogue coverage is not acceptance of autonomous flight or combat.

The command system discovers the installed control definitions rather than inventing
IDs. This is broad interface coverage, **not a claim that every possible DCS input or
every natural-language phrasing has been implemented or flown**.

Enable **Enable cockpit commands (single-player)** in companion Settings.
Aircraft detection selects the FC3, P-51 or F-14 module automatically; F-15C belongs
to FC3. The main window and Settings show the detected aircraft/module, or explain
that fresh simulator status is unavailable. Unknown aircraft have no fallback module.
Use the matching Saved Games profile and keep the companion running. Catalogue-mode
local/cloud assistants can propose discovered commands through the shared executor;
legacy conversation-only paths have different limits. Direct commands and model
interpretation must preserve the same requested meaning and checks. Requests never
supply executable Lua. Current semantic acceptance gaps remain in issue #52.

Shared phrases resolve through that module's mappings into the installed catalogue.
Full/idle throttle uses the documented global throttle axis across these modules;
gear, flaps, airbrakes and lights use module-specific names or reviewed BIOS values.
Catalogue discovery includes the installed bindings, but an unavailable cockpit-device
binding stays unavailable. A catalogue entry alone does not make every control executable.
The bridge does not yet provide seat auto-detection.

### P-51 and F-14 gear/flaps

The native bridge now accepts the installed, discrete cockpit-device bindings for
`gear up`, `gear down`, `flaps up` and `flaps down` on P-51/TF-51 and F-14 variants.
It resolves the current aircraft's catalogue and preserves its device, command and
value, using `Export.GetDevice(...):SetCommand(...)`. Only these reviewed command
names are enabled for cockpit devices; held/release bindings and other device
commands remain unavailable. Existing FC3 gear telemetry/envelope checks are unchanged.

Installed DCS 2.9.31.29434 evidence: P-51 gear uses device 12/action 3004 with
0.2 up and 0.1 down; flaps uses 12/3002 with 1 up and 0 down. F-14 gear uses
18/3016 with 0 up and 1 down; normal flap keys use 19/3998 with 0.8 up and 0.5
down. These are key-command values, not BIOS lever-axis positions. The adapter reads
them from the live catalogue rather than embedding these numbers in its dispatcher.

Reinstall the supplementary bridge with DCS closed after updating. For live acceptance,
start an unpaused single-player P-51 or F-14 pilot cockpit, enable cockpit commands,
and confirm automatic aircraft detection. Test flaps down/up on the ground; test
gear up/down airborne in a suitable landing configuration. Observe the lever and
actual surfaces/gear. A sent acknowledgement establishes dispatch only, not physical
movement. No automatic retry or emergency/gear-lock override is performed. Repeat
after changing aircraft to check that the catalogue switches with it.

**Debug · execution checks** controls diagnostic details in replies. Permissions,
session freshness, aircraft identity, pause/multiplayer restrictions, bounds and
verification remain enforced regardless of this setting. Existing saved gear/general
permissions remain readable without broadening access; saving Settings replaces them
with the unified cockpit-command choice. New installations default execution off.

## Chat usage

| Request | Meaning |
| --- | --- |
| `commands` | Browse the current aircraft's available commands. |
| `commands gear` | Filter the catalogue by a word. |
| `commands F-14B radio` | Browse another aircraft's definitions. |
| `set COCKPIT_LIGHTS to 32767` | Set the named P-51 control to its declared numeric position. |
| `increase <ID>` / `decrease <ID>` | One declared INC/DEC step. |
| `toggle <ID>` | One advertised TOGGLE action; never retried. |
| `press <ID>` | A 150 ms binary button press, followed by release. |
| `command <ID> variable_step -1000` | A bounded signed relative step. |
| `command <ID> set_string <text>` | A declared string input, bounded to one line. |
| `do <exact native command name>` | Send a resolved native binding; bindings with a release receive it after 200 ms. |
| `axis Throttle Both 0` | Set a global axis to its normalized midpoint; position persists until another input changes it. |
| `jester silent 1` | Send Heatblur's named proxy command with its encoded numeric argument. |

Exact unique control descriptions can replace IDs in `set`, `increase`, `decrease`,
`toggle` and `press`. Unknown or ambiguous names fail locally. A value represents the
installed interface's units, not automatically a percentage, radio frequency or switch
label. Jester values follow [Heatblur's command reference](https://f14.manuals.heatblur.se/dcs/jester_set_commands_ab.html);
mission-target commands require its named mission objects/zones. RIO controls do not
implicitly grant Jester authority, and seat availability remains a live-test concern.

## Coverage and limitations

- FC3 family: F-15C, A-10A, Su-25/T, Su-27/33, J-11A, MiG-29A/G/S. The native catalog
  reads the same resolved profile used by DCS Controls. It depends on the internal
  `Input.Data` API in the installed build. It includes unavailable entries with reasons.
- P-51D, P-51D-30-NA, TF-51D: all 107 installed BIOS controls with input interfaces.
- F-14A-135-GR, F-14B and F-14BU: all 443 installed BIOS controls with input interfaces,
  including pilot and RIO controls. BU-specific proxy commands are restricted to BU.
- Jester/Iceman: named fixed proxy IDs found in the installed Heatblur command file;
  the sentinel is excluded. Acknowledgement proves dispatch, not that Jester complied.
- Native global axes accept explicit values from -1 to 1, with no automatic return to
  neutral. The documented thrust axes are inverted: -1 is maximum and +1 is minimum;
  0 is the midpoint, not idle. These new paths have not been flight-tested.
- Native profiles supplement the P-51 and F-14 BIOS catalogs. Bindings requiring a
  cockpit device are not sent through the global-command adapter. BIOS controls absent from its definitions remain
  unavailable. Some momentary controls have ambiguous metadata and require explicit
  `press` or are refused; unknown release positions are never guessed.

Execution requires fresh matching aircraft/session status, single-player and unpaused
simulation. BIOS set-state verification requires a matching declared input/output
range and fresh identity/control telemetry. Even a verified switch position does not
prove the requested system effect. Other operations report sent/unverified. An uncertain
result is never automatically retried. A release must not be sent to a replacement
aircraft/session. Settings default execution off for new installations.

Full catalogue export (FC3 needs a running updated bridge):

```powershell
.venv/Scripts/dcs-chat.exe commands --dcs-dir "$env:USERPROFILE/Saved Games/DCS" --aircraft F-14B --output F-14B-commands.json
```

The installed [DCS-BIOS input interfaces](https://github.com/DCS-Skunkworks/dcs-bios/blob/main/Scripts/DCS-BIOS/doc/userguide.adoc)
are validated at dispatch. Proprietary game scripts are read in place and not bundled.

## Installed FC3 catalogue check, 2026-11-24

| Aircraft | Catalogue entries | Eligible discrete bindings | Eligible axes |
| --- | ---: | ---: | ---: |
| A-10A | 365 | 335 | 12 |
| F-15C | 381 | 351 | 12 |
| J-11A | 376 | 346 | 12 |
| MiG-29A | 356 | 326 | 12 |
| MiG-29G | 356 | 326 | 12 |
| MiG-29S | 358 | 328 | 12 |
| Su-25 | 347 | 317 | 12 |
| Su-25T | 362 | 332 | 12 |
| Su-27 | 375 | 345 | 12 |
| Su-33 | 385 | 355 | 12 |

Eligible means dispatch is implemented, not that every listed binding has been live-tested.
Shared DCS view/interface bindings are included in the native profile counts.

P-51 native profiles add 176–178 eligible discrete bindings and 12 axes. F-14 native
profiles add 222 eligible discrete bindings and 12 axes; these are the pilot native
profiles, with RIO controls supplied through BIOS. F-14A/B expose 45 Jester/Iceman
proxies; BU exposes 57. Definitions overlap, so these counts must not be summed as
unique aircraft functions. Early/export F-14A variants lack aliases in the installed
BIOS definitions and are not currently enabled.
