---
name: evaluation-design
description: Designs an offline evaluation with the user before results are seen (the question, splits, measures, baseline and decision rule), writes it as a protocol that the user locks, has a read-only auditor check it, and compares runs with the bundled scripts. Use before measuring whether a retrieval or ranking change helps.
argument-hint: "<suite folder, e.g. evals/search>"
disable-model-invocation: true
allowed-tools:
  - Bash(python3 -I "${CLAUDE_SKILL_DIR}/scripts/protocol.py" status *)
---

# Evaluation design

Request: $ARGUMENTS

Design the evaluation in the suite folder named in the request. If none is named, ask, and suggest `evals/<name>`.

The risk is a ruler that bends to the results: a measure, a split or a threshold chosen after seeing which system wins. So the protocol is written before any confirm result exists, the user locks it, and you never touch the confirm split. The standards are in `.claude/rules/evaluation.md`; this skill is the procedure.

The scripts cover ranking and retrieval with TREC-format qrels and runs. For another kind of task, steps 1 to 8 still apply, but say that `compare_runs.py` does not.

Ask the user one question at a time, each with your recommendation and the reason.

## Steps

1. **Check the state.**
   `python3 -I "${CLAUDE_SKILL_DIR}/scripts/protocol.py" status "<suite>"`
   An error about a missing `protocol.json` means the design has not started: go on with step 2. If the suite is locked and unchanged, the design is done: go to step 9. If the user wants to change a locked protocol, say that it needs their `lock --revise`, a reason in `protocol.md`, and that results under the old protocol stay as they were reported.

2. **Agree on the question.** Which decision does the evaluation serve (for example: replace the baseline with the candidate)? What is one item (a query, a user, a session)? Where do the queries and judgements come from, and how old are they? Write down what the offline measure cannot tell: logging and position bias, documents nobody judged, the gap between the measure and what users value.

3. **Split.** Decide the dev and confirm splits and what they are split by (query, user or time), so that nothing leaks from one to the other or from the training data. The confirm qrels live outside the repository, where the user puts them. If the split does not exist yet, write the command that makes it and have the user run it in their own terminal; take only the path from them. Do not open the confirm qrels, list their folder or read anything derived from them per query.

4. **Explore, on the dev split only.** With the user, read a sample of the baseline's output: its best, its worst and some random items, not only failures. Keep notes (item, what went right or wrong, tags) in the project's place for working notes, not in the suite folder. Then turn the notes into criteria:
   - Make each judgement checkable: yes or no, an ordered scale with a description of every level, or a label with a reason.
   - Decide in code what code can decide (format, counts, presence, whether a quoted span is in its source). Only the rest needs a judge.
   - Look at how each criterion spreads over the sample. One that gives the same answer for every item tells nothing: rework it.
   - Count the errors of the input (a broken query, a missing document, a wrong judgement) apart from the errors of the system.

5. **If a model will judge,** write the judge's specification and its validation plan into `protocol.md`: one criterion per call, the scale with every level described, an explicit "cannot tell", the model and version pinned, the prompt kept in a file listed under `frozen`, how many items a person labels and who, and that the judge's scores count only after its agreement with those labels is measured. Say so when the judge comes from the same model family as a system under test. The judging runs in the project's own code, not in this session.

   Plan the measurement for `judge_agreement.py`: people label a random sample of the items (not items picked by the judge's score), about 100 or more; labels used to tune the judge's prompt are kept apart and not reused; the judge also labels the rest. It takes `labelled.csv` (`item,human,judge`) and `unlabelled.csv` (`item,judge`):
   `uv run python "${CLAUDE_SKILL_DIR}/scripts/judge_agreement.py" labelled.csv unlabelled.csv`
   It reports agreement and both error rates for yes/no labels, and the mean estimated with the judge's help (PPI++) next to the human-only one. Report those two estimates and the ratio of their interval widths, not the judge's raw mean.

6. **Write the protocol.** `protocol.md` in prose: the question, the item, the splits and how they were made, the primary measure and why, the baseline, the smallest difference that matters and what it is worth, the decision rule, what was looked at before the lock, and the limits from step 2. `protocol.json` for the scripts:

   ```json
   {
     "primary": "nDCG@10",
     "measures": ["nDCG@10", "R@100"],
     "baseline": "bm25",
     "alpha": 0.05,
     "min_effect": 0.01,
     "test": "randomization",
     "dev": {"qrels": "dev.qrels"},
     "confirm": {"qrels": "~/evaluation-holdout/search/confirm.qrels"},
     "frozen": ["queries.dev.tsv"]
   }
   ```

   `baseline` is the baseline run's file name without its extension; the confirm qrels must be a file of their own (every script stops, locked or not, when the dev qrels or a `frozen` entry is the same file); `test` is `randomization` or `t` (where every query differs by the same amount, the t test is undefined and gives no decision; such a comparison still counts in Holm's adjustment of the others, and its adjusted p-value is undefined); paths start at the suite folder. Take `min_effect` from the user and from what a difference is worth, never from the differences seen in step 4. One primary measure; the others are descriptive.

   With the draft written and runs at hand, run the comparison of step 9 on the dev split (it is marked exploratory) and read the share of the top k that is judged, the queries without a relevant document and the unanswered queries. A candidate that retrieves many unjudged documents cannot be compared fairly with these qrels. Fix `min_effect` before you look at the differences.

7. **Audit.** Start the `evaluation-auditor` agent with the suite's path and nothing else from this conversation. Open each line it cites, drop a finding whose quote does not exist or does not say what the finding claims, and say how many you dropped. Report the rest by severity and change the protocol where the user agrees.

8. **Hand over the lock.** The user runs it in their own terminal, outside Claude Code: `python3 -I .claude/skills/evaluation-design/scripts/protocol.py lock <suite>`. Do not run it yourself; the script refuses inside Claude Code. It treats a lock as unreadable when its date is not a UTC time that exists, written as the script writes it, or its revision count is not a count. Afterwards confirm with the command of step 1.

9. **Compare,** once the runs exist:
   `uv run python "${CLAUDE_SKILL_DIR}/scripts/compare_runs.py" "<suite>" <baseline run> <other runs>`
   It needs `ir-measures` and `scipy` in the project's environment. Report the mode line first (exploratory or development), then the warnings and the tables as printed, then your reading, kept apart from the numbers. For the confirmation, give the user the same command with `--confirm` (and `--json <new file>` in an existing folder if you are to read the result; it holds the warnings too; the name `confirm-runs.jsonl` next to the confirm qrels is taken, in any letter case) to run in their own terminal, and read only what they hand you. A run none of whose queries is judged in the qrels (a run for another split, say) stops the comparison before anything is scored or counted. A confirmation is used once per lock: if the report says the confirm split was used before, say so with the result.
