# Expanded mutation review

Linux / CPython 3.12 / mutmut 3.8.1, synthetic tests only. Local exploratory scope:
`core/lifecycle.py` and `core/dcsbios.py`. The first campaign reported 359 mutants:
286 killed, 64 survived, 9 timed out. No mutants were unchecked or excluded.

After adding semantic tests, the second campaign reported **320 killed, 30 survived,
9 timed out**. Timeouts are not counted as kills. All lifecycle mutants were killed;
the unresolved outcomes belong to the BIOS module. CI now gates axes plus lifecycle
with the existing rule that any non-killed outcome fails the job.

New tests cover absent initial session details, unrelated login/startup lines,
command-line retention, last-word memory access, zero-time observations, mixed known
and unknown timestamps, rejected non-finite timestamps, non-ASCII byte decoding,
repeated malformed headers and precise truncated-record errors.

## BIOS review still open

The BIOS campaign is not a green gate yet. Several remaining survivors only change
error wording, and some appear equivalent: string splitting at the first NUL versus
splitting all NULs then selecting the first element; ASCII codec name case; reading a
third byte before a 16-bit mask; false versus None in truth-tested private flags.
These observations are not blanket exemptions. Record individual equivalence decisions
before allowing any survivor in a future gate.

Nontrivial survivors include sync-marker offset handling (`decode_writes` mutant 9),
seen-byte slice bookkeeping (`ExportMemory.apply` mutant 16), and record/lookahead
boundaries (`StreamDecoder._record` mutants 34, 50–52, 57, 59). Nine timeout outcomes
need individual review: decode_writes 10/39/40, _advance 1/10/22, _record 36/45,
and _reject 5. A timeout can expose a non-terminating mutant, but is not evidence that
the production implementation hangs.

Issue #7 remains open for BIOS survivor review, parser, writer, transactions, installer
and action safety. The expanded work does not establish complete mutation coverage.

## Parser, writer and plan campaign

An isolated Linux campaign expanded the exploratory scope to `lua_data.py`,
`binding_edit.py` and `change_plan.py`: 960 mutants, initially 674 killed, 280 survived
and 6 timed out. After adding semantic cases, the second run recorded **691 killed,
263 survived and 6 timed out**, with none unchecked or excluded. These results are
not a passing mutation gate; CI remains scoped to axes and lifecycle.

The added cases check insertion immediately adjacent to an existing member, nested
implicit-array insert/remove refusal, whole-group command identity validation,
changed modifier chords against native conflicts, removed lists without added lists,
and the positive curvature boundary. These kill write-safety mutations rather than
asserting arbitrary error wording. Remaining parser/validator outcomes still require
individual review; no blanket equivalence exemptions have been made. Raw reports
remain local under `.git/writer-mutation-results2.txt` and `.git/writer-mutation2.log`.
