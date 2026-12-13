# Review

A starting point: trim and extend these rules for the project. They apply to `/code-review`, `/ml-review`, `/design-review` and any review you ask for, and to checking your own work.

## What to report

- Report defects that affect correctness, security, data integrity, reproducibility or compatibility. Skip style and formatting; the formatter and linter own those.
- For each finding give the severity (blocker, major or minor), the condition under which it goes wrong, the evidence (file and line, quoted) and the impact. Suggest a fix only when it is clear.
- Say what you checked and what you did not. "No findings" covers only what you checked; never present it as a guarantee.

## Changes and tests

- Look across the change, not only the diff: tests, structure, dependencies, documentation and CI or release steps that it affects.
- For a fix, check separately that it works and that it breaks nothing else: inputs at the same boundary, other call paths, the state after a failure, compatibility. Expect a regression test that fails without the fix.
- Tests should check behaviour a user relies on, not restate the implementation. Tests that need external services or large data belong apart from the unit tests.
- Limits (sizes, counts, time) need a stated unit and scope, and tests at the boundary and past it.
- A change meant to keep behaviour (formatting, refactoring, renaming, moving) needs evidence that outputs match before and after, with the unit of comparison and what was not compared.
- Results already produced (logs, records of past runs) are not rewritten to look tidier.

## Performance and result claims

- Comparisons must use the same data, settings and environment, and say how they were measured (warm-up, repetitions, aggregation). Check that other inputs and paths did not get worse.
- Keep estimates apart from measurements, old results from new ones, and configured values from measured ones (e.g. a memory limit versus memory used).
- Decision rules (thresholds, pass/fail) are fixed before the results are seen.
