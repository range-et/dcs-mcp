# Catalogue and confirmation mutation regression

2026-11-25: **15 selected mutants killed; 0 survived; 0 timeout; 0 errors.**
All were caught on the first pass; no additional tests or production fixes were
needed for this campaign. This is a focused guard check, not exhaustive mutation
coverage or a claim of live aircraft or language-model correctness.

| Mutant | Behavior protected | Result |
| --- | --- | --- |
| catalogue-confidence | Low-confidence proposals remain uncertain | Killed |
| catalogue-numeric-bounds | Values stay within installed interface bounds | Killed |
| catalogue-extra-arguments | Reject unexpected tool arguments | Killed |
| catalogue-global-alias | Distinct controls keep globally unique tool names | Killed |
| catalogue-retrieval-limit | Keep the model's candidate set bounded | Killed |
| catalogue-direction | Do not promote the opposite command direction | Killed |
| catalogue-fixed-identity | Revalidate fixed arguments before dispatch | Killed |
| catalogue-ambiguous-name | Reject ambiguous selected tool names | Killed |
| catalogue-unavailable | Unavailable tools cannot become proposals | Killed |
| dialogue-one-shot | Consume confirmation once; prevent replay | Killed |
| dialogue-expiry | Reject confirmation at its expiry boundary | Killed |
| dialogue-session | Bind confirmation to the original aircraft/session | Killed |
| dialogue-confirmation | Require an affirmative response before dispatch | Killed |
| dialogue-pause | Preserve the pause guard and explicit resume confirmation | Killed |
| dialogue-chat-isolation | Keep pending actions separate between chats | Killed |

The unchanged baseline passed **281 tests** across `test_natural_commands.py`,
`test_cloud_commands.py`, `test_catalog_tools.py`, and `test_command_dialogue.py`.
The runner copied source and tests into a temporary directory, set `PYTHONPATH`,
checked import provenance, and ran each exact source replacement separately with a
60-second timeout. Model, cloud and aircraft interfaces were mocked by the tests.
No live source was mutated, no aircraft commands were issued, and no process was
restarted. Pytest errors are reported separately from mutant kills.

Reproduce with the development environment:

```powershell
.venv/Scripts/python.exe scripts/check_natural_mutations.py --campaign catalogue-dialogue --output .git/catalogue-dialogue.json
```

[Detailed results](catalogue-dialogue.json) contain exact replacements, failing
test names, and SHA-256 hashes of source decoded as UTF-8 and normalized to LF.
The runner verifies each replacement has exactly one matching location. Its
original 18-mutant natural-language campaign remains available as `--campaign natural`;
the final source also passed that campaign again: **18/18 killed** against the
same 281-test baseline. [Follow-up results](natural-language-followup.json) record
the current hashes separately; the original historical ledger is unchanged.
