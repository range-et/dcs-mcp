# Command adapter mutation review — 24 November 2026

All **547 previously non-killed mutants** (545 survivors and two timeouts) were
reviewed individually. Strengthened tests kill **398 more mutants**, including both
timeouts. No production command behavior was changed to improve the score.

| Module | Generated | Killed | Equivalent | Observable diagnostic changes | Timeout |
| --- | ---: | ---: | ---: | ---: | ---: |
| Catalogue actions | 662 | 599 | 7 | 56 | 0 |
| Native commands | 419 | 385 | 4 | 30 | 0 |
| Command routing | 547 | 495 | 16 | 36 | 0 |
| Total | 1,628 | 1,479 | 27 | 122 | 0 |

The raw kill rate is **90.85%**, up from 66.40%. The 122 diagnostic survivors are
**not equivalent**, not excluded, and not counted as kills. Their exact diffs alter
capitalization or add `XX` around displayed prose; they do not change dispatch,
permissions, arguments, cancellation, result flags, or the meaning of uncertainty
warnings. Tests require useful failure guidance but deliberately do not freeze every
letter of prose. This is a reviewed exploratory campaign, **not a 100% mutation gate**.
The separate core CI gate still requires all 260 generated mutants to be killed.

## Evidence and scope

- [Catalogue decisions](catalog-actions.json), [native command decisions](native-commands.json),
  and [routing decisions](command-chat.json) contain all 547 original non-killed IDs,
  exact diffs, baseline/final outcomes, classifications, and rationale/test references.
- [Full final results](results.txt) include every one of the 1,628 generated mutants.
- [Manifest](manifest.json) records the baseline commit, runtime, counts and normalized
  source/test SHA-256 hashes. Mutation IDs are valid only for this source revision.
- No final mutant is timed out, unchecked, skipped, or unclassified. All reviewed
  behavioral test gaps are killed. Older BIOS/parser/writer campaigns documented in
  `../history/mutation-review-2026-11-17.md` are outside this review.

## What the additional tests establish

The 115 added cases and strengthened existing assertions cover independent
momentary-control metadata, cover exceptions, interface bounds and exact advertised
actions, telemetry freshness, missing timestamps, observation cleanup, profile and
session forwarding, early cancellation, bounded polling, UTF-8 under a Windows
legacy locale, Jester's complete proxy-ID domain and variant restrictions, catalogue
browsing, Unicode command-name normalization, and accurate send/release reporting.
Fixtures use synthetic catalogues and mocked transport; they send no live DCS inputs.

One initial equivalence hypothesis was rejected during review: an `ExportMemory`
value can exist without a receive timestamp. A new regression kills the mutation
that would accept such an observation as fresh. Missing diagnostic messages also
received assertions; they were not dismissed as cosmetic.

## Why the 27 equivalents are equivalent

Each ID and its assumptions is recorded in the JSON ledgers:

- Six catalogue serialization-mode changes leave the current scalar-only BIOS input
  and output models unchanged. Proof tests verify the field types, absence of custom
  serializers, and identical outputs across the exact mutated modes. Re-review when
  model fields, serializers, or Pydantic behavior change.
- Three codec-name casing changes resolve to the same ASCII/UTF-8 codec.
- Two Jester range mutations change redundant checks: the preceding allowlist already
  rejects the changed sentinel/endpoint. All possible `100xx` IDs and the adjacent
  `10100` value are exercised for all three F-14 variants.
- Ten regex mutations only change letter case or duplicate a letter range under
  `re.I`; operators, escapes, groups, case-insensitive sets and captured text are
  identical. This does not generalize to arbitrary regex uppercasing.
- One empty-input fallback changes an internal non-command verb to another
  non-command verb. Both follow the same conversation fallback.
- Five aircraft sort mutations cannot change the selected match because current
  aircraft IDs have disjoint exact/space-delimited prefix matches. A regression
  enforces that invariant; adding space-containing IDs requires another review.

## Reproduce on Linux

Use a fresh disposable checkout at this PR revision, with no old `mutants/` cache.
Run `uv sync --locked`, then replace only the `[tool.mutmut]` section in that copy
with the following configuration (the main checkout retains its core CI gate):

```toml
[tool.mutmut]
source_paths = ["src"]
only_mutate = ["src/dcsctl/adapters/catalog_actions.py", "src/dcsctl/adapters/native_commands.py", "src/dcsctl/adapters/command_chat.py"]
pytest_add_cli_args_test_selection = ["tests/test_catalog_actions.py", "tests/test_native_commands.py", "tests/test_command_chat.py", "tests/test_command_mutations.py", "tests/test_catalog_mutation_review.py", "tests/test_native_mutation_review.py", "tests/test_routing_mutation_review.py"]
pytest_add_cli_args = ["-p", "no:cacheprovider"]
```

```sh
uv run mutmut run --max-children 4
uv run mutmut results --all true > adapter-mutation-results.txt
```

Run unit coverage separately with the normal configuration: `uv run pytest --cov`.
Neither mutation nor unit coverage measures comprehensive in-flight behavior.
