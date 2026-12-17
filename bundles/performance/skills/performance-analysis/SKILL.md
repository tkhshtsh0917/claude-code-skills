---
name: performance-analysis
description: Finds where a command spends its time and proposes optimizations ranked by evidence. Measures first with the bundled timing and profiling scripts, has a read-only analyst propose changes, and judges a candidate version against a rule set before measuring. It proposes and measures; it does not change the project's code. Use before optimizing Python or PyTorch code.
argument-hint: "<the command to speed up, or the code it runs>"
disable-model-invocation: true
allowed-tools:
  - Bash(python3 -I "${CLAUDE_SKILL_DIR}/scripts/compare_timings.py" *)
---

# Performance analysis

Request: $ARGUMENTS

Find where the time goes in the work named in the request, propose what to change, and, once a candidate version exists, say whether it is faster.

The risk is an optimization argued from reading code: a change that looks faster, is not, or is faster only because it computes something else. So nothing is proposed without a measurement that shows the cost, the improvement that counts is fixed before measuring, and a speedup is reported only together with the check that the output did not change. The standards are in `.claude/rules/performance.md`; this skill is the procedure.

The scripts cover work that one command reproduces: a function behind a benchmark script, a batch job, one training or inference step. For a running service under load, steps 1 and 5 to 7 still apply, but say that the scripts do not measure it.

Ask the user one question at a time, each with your recommendation and the reason. Do not edit the project's code in this skill; scratch files go under `.performance/`.

## Steps

1. **Agree on what is measured.**
   - The command: one that repeats the work with a fixed input and seed, and ends. If none exists, propose a small benchmark script and have the user agree to it first.
   - The clock: the wall time of the whole process, or, when start-up and loading should not count, a time the command prints itself as its last output line (`{"seconds": 1.23}`). A command that times GPU work must wait for the device before it reads the clock; look up how in the documentation of the installed framework version. Every run is a new process, so first-call costs (device start-up, kernel compilation, caches filled on first use) recur in every run and the script's `--warmup` cannot remove them: if they should not count, the command must call the work once before it starts its clock. Say which choice was made.
   - The improvement that counts: the share by which a new version must be faster (default 0.05). Take it from what a gain is worth to the user, never from results.
   - What must not change: the outputs exactly, within a stated tolerance, or a quality measure within a stated bound, and the test or command that shows it.

2. **Check where it can run.** If the work needs a GPU, check from this session, with the project's interpreter, that the device is reachable. Inside Claude Code's sandbox on macOS, Metal (MPS) is not. When the device cannot be reached here, do not measure on the CPU instead and do not ask to switch the sandbox off: give the user the commands of steps 3, 4 and 7 to run in their own terminal, and read the files they produce. Both versions of a comparison must be measured the same way, in the same place.

3. **Measure the baseline.**
   `python3 -I "${CLAUDE_SKILL_DIR}/scripts/measure.py" run baseline --min-improvement <share> -- <command>`
   Add `--reported` for a printed time, and `--python <interpreter> --packages <names>` to record the versions of the packages that matter. The file goes to `.performance/baseline.json` and is never replaced: a new measurement needs a new name. Report the line it prints. If the runs spread widely, say so and measure again with more `--runs`.

4. **Profile.** For Python code:
   `<the project's python> "${CLAUDE_SKILL_DIR}/scripts/profile_run.py" --out .performance/baseline.profile.md <script> <arguments>`
   (`-m <module>` for a module; `--memory` adds Python allocations). The profiler distorts times and cannot see inside native or GPU code: where the profile points at a framework call, profile that part with the framework's own profiler from a scratch script under `.performance/`, written from the documentation of the installed version, not from memory.

5. **Analyse.** Start the `performance-analyst` agent with the command, the paths of the timing file and the profiles, and what must not change (step 1); give it nothing else from this conversation. Open every line and profile row it cites, drop a proposal whose evidence is not there or does not say what the proposal claims, and say how many you dropped.

6. **Report, then stop.** Give the baseline as printed, then the proposals in the analyst's order: the evidence, the most the change could save (the share of time it touches), what it risks, and how to verify it. List what was not examined. The user decides what to try; making the change is a separate task.

7. **Judge a candidate,** once a changed version exists. If both versions can run side by side (a flag, a second script, a second worktree):
   `python3 -I "${CLAUDE_SKILL_DIR}/scripts/measure.py" pair <before> <after> --before "<command>" --after "<command>" --min-improvement <share>`
   Otherwise measure the candidate with `run` under a new name, in the same place and way as the baseline. Then:
   `python3 -I "${CLAUDE_SKILL_DIR}/scripts/compare_timings.py" .performance/<before>.json .performance/<after>.json`
   Report the warnings and the decision as printed. "No decision" is not "no difference": say what would settle it (more runs, a paired measurement). Report "faster" only together with the result of the check from step 1 that the output did not change; if that check was not run, say so in the same sentence.
