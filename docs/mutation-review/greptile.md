# PR 42 Greptile regression review

All six findings from the review of `2083061` were reproduced before correction.
The behavioral regressions use fake process/command boundaries and the actual Lua
5.1 hook with synthetic DCS APIs. No simulator input was sent.

- Listing a single control now creates a prompt. It does not execute the control.
- Startup retains process ownership in memory before writing its record. Missing
  and partially written owner records cannot prevent cleanup of the launched process.
- Cleanup failure makes the overall run fail, preserves the model outcome separately,
  and returns a nonzero CLI status. The final log contains that failure.
- Explicit pause clears the active flight step. A new step can then start.
- Evaluation sorts samples within one session. All 24 permutations of mixed sampler
  and tool observations produce the same chronological gate and final-state results.
  Multiple sessions are rejected before evaluating crossings.
- Tk and native panel styling comes from pinned Monad tokens. Tests check generated
  files against upstream and check the actual consumers. Tk dark/light configurations
  also passed a local real-widget smoke check.

Validation: 1,520 tests passed with 100% measured Python statement and branch
coverage. Strict mypy, Ruff checks and formatting, and wheel/sdist builds passed.
The original waypoint flight still passes when reevaluated by timestamp. This
is recorded evidence, not live acceptance of the new hook or styling.

The focused campaign killed 11/11 mutations, with no survivors, errors or timeouts.
[Raw results](greptile-results.json) include the mutations, failing tests and source
hashes. This is a bounded regression campaign, not an exhaustive mutation score.
Run `uv run python scripts/check_natural_mutations.py --campaign greptile --output result.json`.

## Cached-owner follow-up

Greptile's follow-up found that a stale MCP client could remove the ownership record
for a newer terminal-started mission. The regression was reproduced before correction.
Record publication is now atomic. Publication and compare/remove use the same OS
lock. Cleanup removes a record only when the complete stored owner matches the
process being closed. A replacement or unrecognized record is preserved and returns
`ownership_changed`. Cached ownership remains available if publication fails.

Regressions cover replacement before and during shutdown, a reused PID/path with a
different launch time, malformed records, and a fresh client stopping the newer
mission. They also check that record publication, comparison and removal hold the
shared lock. The owner-file-only mutation initially timed out because its wrong-process
branch reached the real wait timer. The synthetic harness now replaces that wait
and window-close boundary. The rerun killed all 11 mutants without errors or timeouts.
