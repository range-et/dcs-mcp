# Natural-language command mutation regression

2026-11-25: **18 selected mutants killed; 0 survived; 0 timeout; 0 errors.**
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
