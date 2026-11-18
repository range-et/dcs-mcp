# Pre-alpha security and dependency review

Reviewed 2026-11-17 against implementation `5a45e1e`. This is a scoped engineering
review, not a release approval or third-party security assessment. Issues #3, #7,
#34 and #35 retain their outstanding release requirements.

## Trust boundaries

| Boundary | Current controls | Remaining limits |
| --- | --- | --- |
| Local input files | Literal-only Lua parser; byte/token/depth bounds; source spans; hash-bound plans; scoped targets; OS transaction lock; backups and atomic writes | Offline default helpers remain unsupported. An account able to modify the process/files is not isolated from the tool. Full assignment plans remain open. |
| Hook installation | Separate GUI hook only; hash-checked predecessor; journalled upgrade/restore; linked-path refusal; DCS must be closed | Prototype hooks are predecessors, not inferred-owned files. Local status/request evidence is retained. |
| Supplementary requests | Session, sequence, expiry, bounded text, command allowlist; no eval or arbitrary Lua; single-player checks for actions | File transport relies on the user's filesystem permissions. Session IDs are freshness markers, not authentication secrets. |
| BIOS TCP and command UDP | Client connections/commands target loopback; bounded frame parser; installed definitions; freshness and hook session checks | The user-installed BIOS server owns its listener configuration. We do not reconfigure its network exposure. |
| BIOS multicast | Bounded input and explicit stale/unobserved fields | Receiver joins the default interface and binds UDP 5010 on all interfaces. Multicast is unauthenticated and may accept LAN-injected observations; it is not a localhost-only security boundary. Lighting confirmation uses TCP. |
| DCS process | Discovered executable, fixed argument list, validated mission suffix/file; no shell interpolation; cleanup targets only the owned PID | Launch behaviour is observed, not a stable vendor guarantee. No force kill. |
| Screenshots/logs | Local output by default; game-render screenshot path | Screenshots/logs may contain names, paths or chat. Publishing them is separate from capture. |

No remote service, arbitrary command runner, process-memory reader, injected game code,
or TrackIR SDK is shipped. Tracked-file inspection found no game missions, third-party
binaries, Touch Portal page assets, screenshots or proprietary module files. The build
packages project code and its own Lua resource; fixtures are synthetic.

## Runtime inventory

Versions come from `uv.lock`; licence identifiers below come from installed distribution
metadata. This inventory does not replace review of full licence texts/notice obligations
for a release or resolve DCS/module permissions in [legal.md](legal.md).

| Distribution | Version | Declared licence |
| --- | --- | --- |
| annotated-types | 0.8.0 | MIT |
| pydantic | 2.14.3 | MIT |
| pydantic-core | 2.50.4 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| hidapi (Windows only; added 2026-11-18) | 0.15.0 | Metadata classifiers list BSD and GPLv3; bundled HIDAPI notices require release review |

The Windows HID dependency is used only for enumeration, descriptor retrieval and
bounded input reads. No write/feature-report API is called. The dated audit and SBOM
below predate this addition and do not cover hidapi; refresh the release inventory
and advisory scan before distribution.

`pip-audit 2.10.1` found no known advisories for these five pinned runtime dependencies
on 2026-11-17. This is a dated advisory-database result, not proof of absence of bugs.
[CycloneDX runtime inventory](runtime-sbom.cdx.json) records that scan. It excludes Python,
Windows, DCS, installed DCS-BIOS/Touch Portal and development/build dependencies; a full
release SBOM and development-tool licence review remain open.

Reproduce from the lockfile:

```text
uv export --locked --no-dev --no-emit-project --output-file runtime-requirements.txt
uvx --from pip-audit==2.10.1 pip-audit -r runtime-requirements.txt --disable-pip --no-deps
```

DCS-BIOS is a user-installed interoperability dependency, not bundled code. Lupa is
development-only for executing the project's hook under Lua 5.1 tests. Existing legal
and notice review requirements apply before distributing or copying third-party code.
