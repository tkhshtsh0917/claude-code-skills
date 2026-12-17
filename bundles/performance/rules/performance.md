# Performance

Standards for making code faster. `/performance-analysis` is the procedure; the scripts are in `.claude/skills/performance-analysis/scripts/`.

- Measure first: propose an optimization only for a cost that a timing or a profile shows. Reading code tells where to look, not how long it takes.
- Numbers come from code: take timings from `measure.py` and `compare_timings.py` or from the project's own benchmark, never from an estimate. Report their output as printed, warnings included.
- Rule first: the improvement that counts is fixed before measuring (`--min-improvement`). "Faster" and "slower" need `compare_timings.py` to say so; otherwise report "no decision" with the interval, not a trend.
- Same conditions: compare two versions on the same machine and input, run the same way (both inside the sandbox or both outside), in alternating order where both can run side by side (`measure.py pair`). Name the device and the recorded versions; a result on one machine or GPU does not carry to another.
- GPU work: a clock read before the device has finished measures nothing. Time whole processes, or wait for the device before reading the clock. Each measured run is a new process, so first-call costs recur in every run; a command that should leave them out runs the work once before starting its clock.
- Correct before fast: a speedup counts only when the output is unchanged within the tolerance agreed beforehand. Say which check showed that, or that none was run.
- Order of means: remove work that need not happen, then algorithm and data structure, then batching and data movement, then settings of the libraries in use. Custom native or GPU code comes last and is compared against the library's and the compiler's versions on the target device.
