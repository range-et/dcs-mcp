# Natural-language command mutation regression

Module refactor, 2026-11-25: **29/29 selected mutants killed**. Execution guards
now target `module_commands.py`. Added unknown-aircraft fallback and unified
gear/general permission mutations. Baseline: 398 tests, including the new module
tests. This remains selected regression coverage, not exhaustive mutation coverage.
The catalogue/dialogue campaign also killed all 15 selected mutants on the final
399-test baseline, with no survivors, timeouts or errors in either campaign.

Latest LFM integration, 2026-11-25: **26/26 selected mutants killed**, with no
survivors, timeouts, or errors. Added LFM no-call escalation, timeout, and before/after
cancellation guards. The initial cancellation mutant survived because the test checked
only the exception; asserting that pre-cancelled requests never access inventory or
HTTP killed it on the final run. Baseline: 351 tests across six files, now including
`test_lfm_commands.py`. This remains a focused campaign, not exhaustive coverage.

Previous routing refactor, 2026-11-25: **22/22 selected mutants killed**, with no
survivors, timeouts, or errors. Shared dispatch guards now target `command_routing.py`;
Needle inference guards remain in `needle_commands.py`. Added deterministic-first,
optional-provider, settings-recheck, and cloud-without-Cactus mutations. The baseline
now runs 331 tests across the five test files listed in the script, including
`test_deterministic_routing.py`. The catalogue/dialogue campaign also remains 15/15.
See [routing implementation evidence](../routing-spec.md).

Earlier run, 2026-11-25: **18 selected mutants killed; 0 survived; 0 timeout; 0 errors.**
This is a focused regression campaign, not exhaustive mutation coverage of the new
adapters. It complements the earlier expanded campaign without changing its ledgers.

The first pass killed 16 mutants. Two survived because invalid fixtures combined
independent failure conditions: duplicate Needle calls contained invalid payloads,
and a cloud call with an invalid type also lacked its function payload. Two new
tests isolate those guards using otherwise valid calls. The second pass killed both.

| Mutants | Guard exercised | Final result |
| --- | --- | --- |
| needle-confidence, needle-success | Execution confidence and strict success flag | Killed |
| needle-suppressed, needle-validation | Suppressed calls, grounding and negation | Killed |
| needle-duplicate | Exactly one otherwise valid local call | Killed |
| gear-permission, command-permission | Separate gear and general execution opt-ins | Killed |
| gear-session, dispatch-cancellation | Original session binding and cancellation | Killed |
| conditional-command | No execution of conditional/negated requests | Killed |
| throttle-direction, nonafterburning-aircraft | Inverted throttle sign and afterburner eligibility | Killed |
| cloud-duplicate, cloud-unknown-default | One registered cloud tool without invented defaults | Killed |
| cloud-extra-arguments, cloud-tool-type | Strict arguments and function-call discriminator | Killed |
| cloud-before-cancellation, cloud-after-cancellation | Cancellation around cloud interpretation | Killed |

The unchanged baseline passed **161 tests** from `test_natural_commands.py` and
`test_cloud_commands.py`. Each mutant ran those same tests in a temporary source
copy with an explicit `PYTHONPATH`; an import-path check verified that the isolated
adapter was loaded. Network clients, model clients and aircraft executors were
mocked. No simulator commands were sent, and no production source was mutated.
Each run had a 60-second timeout; pytest errors are reported separately from kills.

Reproduce from the repository with the development environment:

```powershell
.venv/Scripts/python.exe scripts/check_natural_mutations.py --output .git/natural-mutations.json
```

[Machine-readable results](natural-language-results.json) contain each exact
replacement, failing test names, and SHA-256 hashes of the UTF-8 source normalized
to LF before mutation. The runner refuses to proceed if a mutation target no
longer matches exactly once. This evidence concerns tested software guard behavior;
it does not establish natural-language model accuracy or live aircraft effects.
