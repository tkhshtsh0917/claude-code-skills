# Evaluation

Standards for measuring whether a change helps. `/evaluation-design` is the procedure; the scripts are in `.claude/skills/evaluation-design/scripts/`.

- Protocol first: before any result is seen, write down the question, the primary measure, the baseline, the splits, the smallest difference that matters and the decision rule (`protocol.md` and `protocol.json` of the suite). The user locks them with `protocol.py lock`. Results under an unlocked or changed protocol are exploratory; say so whenever you report them.
- Splits: develop on the dev split only. The confirm split belongs to the user: never read, list, copy or score it, and never run `protocol.py lock` or `compare_runs.py --confirm`. If a task seems to need either, stop and ask.
- Numbers come from code: get measures, intervals and tests from `compare_runs.py` or the project's own evaluation code, never by reading result files and estimating. Report the output as it is, including unanswered queries and how much of the top k is judged.
- Claims: one primary measure decides; the others are descriptive. "Better" and "worse" need the protocol's rule to say so; otherwise report "no decision" with the interval, not a trend. For paired per-query scores use a randomization test or a t-test, not the Wilcoxon or sign test, and adjust when several systems are compared.
- Exploration is welcome and labelled: reading failures, finding criteria from examples and trying variants happen on the dev split, and what they suggest is a hypothesis until a locked protocol confirms it.
- Judges: a model's judgement is a measurement with error. Measure its agreement with human labels on a random sample with `judge_agreement.py` before using it, report the judge-assisted estimate (PPI++) next to the human-only one rather than the judge's raw scores, and keep the judge's model, version and prompt fixed and recorded.
- Roles: code aggregates, Claude interprets, the user decides. A protocol changes after results are seen only through the user's `protocol.py lock --revise`, with the reason written into `protocol.md`.
