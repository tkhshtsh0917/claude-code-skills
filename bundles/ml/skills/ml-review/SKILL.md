---
name: ml-review
description: Reviews the current change for ML and IR correctness (numerics, leakage, metrics, sampling, evaluation claims) with a read-only reviewer that has not seen this conversation, then checks each finding's evidence. Use after changing models, losses, samplers, data pipelines or evaluation code.
argument-hint: "[git range or path] [focus]"
disable-model-invocation: true
---

# ML review

Request: $ARGUMENTS

Complements the bundled `/code-review`, which covers general bugs. Do not modify any file during this review.

1. **Collect the change.** If the request names a git range (such as `main...HEAD`) or a path, run `git diff` on it. Otherwise run `git diff HEAD`, and if that is empty, `git show HEAD`. Also run `git status --short` to see untracked files. If the diff is longer than about 60,000 characters, keep the files that touch models, losses, samplers, data and evaluation, and say which files you left out.

2. **Start the `ml-reviewer` agent** with the diff, the list of changed files and the focus from the request. Do not add your own opinion of the change: the reviewer should judge it without this conversation.

3. **Check the evidence.** Open each cited line. Drop a finding whose quoted line does not exist or does not say what the finding claims, and say how many you dropped.

4. **Report** the remaining findings by severity, each with file and line, condition, impact and fix. Then state what was checked and what was not. Offer to fix the findings; do not fix them unasked.
