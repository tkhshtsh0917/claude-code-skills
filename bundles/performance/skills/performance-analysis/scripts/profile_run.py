#!/usr/bin/env python3
"""Run a Python script or module under cProfile and print where the time went.

    profile_run.py [--top 25] [--memory] [--out NEW_FILE] SCRIPT [ARG ...]
    profile_run.py [--top 25] [--memory] [--out NEW_FILE] -m MODULE [ARG ...]

Run it with the project's own interpreter (for example ``uv run python``), from the
folder the script is normally run from. A profile shows where to look, not how long
the code takes: the profiler slows Python code far more than native code, time spent
waiting for a GPU is charged to whichever call waits, and ``--memory`` (tracemalloc)
sees Python's own allocations only. Take timings with ``measure.py``. ``--out`` is taken from
the folder this script starts in, wherever the target moves to.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import cProfile
import runpy
import sys
import tracemalloc
from pathlib import Path

sys.path.pop(0)  # this script's folder; the target's own folder takes its place below

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))  # last, so the target's imports are never shadowed by this folder

from profile_report import memory_table, time_tables  # noqa: E402
from timing_files import TimingError, refuse_links  # noqa: E402


def main() -> None:
    args = _arguments()
    start = Path.cwd()
    out = start / args.out if args.out else None  # fixed now: the target may change the working folder
    _check_out(out, start)

    profiler = cProfile.Profile()
    if args.memory:
        tracemalloc.start()
    failure = _run(profiler, args)
    snapshot = tracemalloc.take_snapshot() if args.memory else None
    peak = tracemalloc.get_traced_memory()[1] if args.memory else 0
    if failure:
        sys.exit(f"error: the target failed ({failure}); no profile is reported")

    report = [f"# Profile of {args.target} (cProfile)", "", *time_tables(profiler, args.top)]
    if snapshot is not None:
        report += ["", *memory_table(snapshot, peak, args.top)]
    text = "\n".join(report)
    print(text)
    if out:
        _check_out(out, start)  # again: the target ran in this process and may have changed the folders
        try:
            with open(out, "x", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except OSError as exc:
            sys.exit(f"error: the report above was not written to {out} ({type(exc).__name__})")


def _check_out(out: Path | None, start: Path) -> None:
    """Exit unless ``out`` is a new file that no symbolic link below ``start`` leads to."""
    if out is None:
        return
    if out.exists() or out.is_symlink():
        sys.exit(f"error: {out} exists; give a new file for --out")
    try:
        refuse_links(out.parent, start)
    except TimingError as exc:
        sys.exit(f"error: {exc}")


def _run(profiler: cProfile.Profile, args: argparse.Namespace) -> str:
    """Run the target as ``__main__`` under ``profiler``; return why it failed, or an empty string."""
    sys.argv = [args.target, *args.arguments]
    sys.path.insert(0, "" if args.module else str(Path(args.target).resolve().parent))
    profiler.enable()
    try:
        if args.module:
            runpy.run_module(args.target, run_name="__main__", alter_sys=True)
        else:
            runpy.run_path(args.target, run_name="__main__")
    except SystemExit as exc:
        return "" if exc.code in (None, 0) else f"exit code {exc.code}"
    except Exception as exc:
        return type(exc).__name__
    finally:
        profiler.disable()
    return ""


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--top", type=int, default=25, help="rows per table (default 25)")
    parser.add_argument("--memory", action="store_true", help="also list Python allocations with tracemalloc")
    parser.add_argument("--out", type=Path, help="also write the report to this new file")
    parser.add_argument("-m", dest="module", action="store_true", help="the target is a module name, as in python -m")
    parser.add_argument("target", help="a script path, or with -m a module name")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="arguments for the target")
    return parser.parse_args()


if __name__ == "__main__":
    main()
