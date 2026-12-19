#!/usr/bin/env python3
"""Time a command over repeated runs and keep the result as a timing file.

    measure.py run  NAME [options] -- COMMAND [ARG ...]
    measure.py pair BEFORE AFTER --before "COMMAND" --after "COMMAND" [options]

``run`` measures one command. ``pair`` measures two versions in alternating order, so
that a machine that warms up or gets busy affects both alike; use it for a before/after
comparison whenever both versions can run side by side. Commands run without a shell.

Each measurement becomes ``.performance/NAME.json`` and is never replaced. The first
file of a comparison also fixes ``--min-improvement``: the share by which a later version
must be faster before ``compare_timings.py`` says so. Decide it before you measure.

Run with ``python3 -I`` (Python 3.9+, standard library only; macOS and Linux).
"""

from __future__ import annotations

import argparse
import shlex
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves the script's folder out

from machine import environment  # noqa: E402
from timed_run import run_once  # noqa: E402
from timing_files import SCHEMA, TimingError, save, target  # noqa: E402


def main() -> None:
    args = _arguments()
    try:
        if args.action == "run":
            jobs = {args.name: args.command}
        else:
            jobs = {args.before_name: shlex.split(args.before), args.after_name: shlex.split(args.after)}
        measure(jobs, args)
    except TimingError as exc:
        sys.exit(f"error: {exc}")


def measure(jobs: dict[str, list[str]], args: argparse.Namespace) -> None:
    """Measure every command in ``jobs`` (name to command), alternating their order, and write the files."""
    if len(jobs) != len(args.names) or not all(jobs.values()):
        raise TimingError("give a command for each name, and two different names for a pair")
    paths = {name: target(args.dir, name) for name in jobs}  # fail before measuring, not after
    surroundings = environment(args.python, args.packages, args.dir)
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    for _ in range(args.warmup):
        for command in jobs.values():
            run_once(command, args.timeout, args.reported)

    runs: dict[str, list[dict[str, Any]]] = {name: [] for name in jobs}
    for round_number in range(args.runs):
        order = list(jobs) if round_number % 2 == 0 else list(reversed(jobs))
        for name in order:
            runs[name].append(run_once(jobs[name], args.timeout, args.reported))

    pair = uuid.uuid4().hex if len(jobs) == 2 else None
    for name, command in jobs.items():
        record = _record(name, command, runs[name], args, surroundings, started, pair)
        save(paths[name], record)
        print(f"{name}: {_summary(runs[name])} -> {paths[name]}")


def _record(
    name: str,
    command: list[str],
    runs: list[dict[str, Any]],
    args: argparse.Namespace,
    surroundings: dict[str, Any],
    started: str,
    pair: str | None,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "name": name,
        "command": command,
        "mode": "reported" if args.reported else "wall",
        "warmup": args.warmup,
        "min_improvement": args.min_improvement,
        "started": started,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "finished_epoch": time.time(),
        "pair": pair,
        "environment": surroundings,
        "runs": runs,
    }


def _summary(runs: list[dict[str, Any]]) -> str:
    seconds = [run["seconds"] for run in runs]
    median = statistics.median(seconds)
    return f"{len(runs)} runs, median {median:.4f} s (min {min(seconds):.4f}, max {max(seconds):.4f})"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)

    run = actions.add_parser("run", help="measure one command")
    run.add_argument("name")

    pair = actions.add_parser("pair", help="measure two versions in alternating order")
    pair.add_argument("before_name", metavar="BEFORE")
    pair.add_argument("after_name", metavar="AFTER")
    pair.add_argument("--before", required=True, help="the command of the version before, as one string")
    pair.add_argument("--after", required=True, help="the command of the version after, as one string")

    for action in (run, pair):
        _options(action)
    # The command follows "--" untouched, so its own options are never read as this script's.
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:cut])
    args.command = argv[cut + 1 :]
    if args.action == "pair" and args.before_name.casefold() == args.after_name.casefold():
        # Run and run are one file where the file system ignores case: the second would be lost after measuring.
        parser.error("a pair needs two different names, and not ones that differ only in letter case")
    if args.command and args.action == "pair":
        parser.error("pair takes its commands with --before and --after, not after --")
    args.names = {args.name} if args.action == "run" else {args.before_name, args.after_name}
    if args.runs < 1 or args.warmup < 0 or args.timeout <= 0 or not 0 <= args.min_improvement < 1:
        parser.error("--runs needs 1 or more, --warmup 0 or more, --timeout above 0, --min-improvement in [0, 1)")
    return args


def _options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--runs", type=int, default=10, help="measured runs of each command (default 10)")
    parser.add_argument("--warmup", type=int, default=1, help="runs of each command to discard first (default 1)")
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds one run may take (default 600)")
    parser.add_argument(
        "--reported", action="store_true", help='take the time from the last output line, {"seconds": 1.23}'
    )
    parser.add_argument("--min-improvement", type=float, default=0.05, help="share faster that counts (default 0.05)")
    parser.add_argument("--python", default=sys.executable, help="the interpreter the command uses, for --packages")
    parser.add_argument("--packages", nargs="*", default=[], help="packages whose versions to record, e.g. torch numpy")
    parser.add_argument("--dir", type=Path, default=Path(".performance"), help="where timing files go")


if __name__ == "__main__":
    main()
