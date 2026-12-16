"""Tables for ``profile_run.py``: functions by own and cumulative time, and allocations by line."""

from __future__ import annotations

import cProfile
import pstats
import tracemalloc
from pathlib import Path

_HEADER = ["| own s | share | cumulative s | calls | function |", "| --- | --- | --- | --- | --- |"]


def time_tables(profiler: cProfile.Profile, top: int) -> list[str]:
    """Two tables of the ``top`` functions: by time in the function itself, and including what it calls."""
    stats = pstats.Stats(profiler).stats  # type: ignore[attr-defined]  # {(file, line, name): (cc, nc, tt, ct, callers)}
    total = sum(entry[2] for entry in stats.values()) or 1.0
    rows = [(key, entry[1], entry[2], entry[3]) for key, entry in stats.items()]

    lines = [f"Total under the profiler: {total:.3f} s", "", "## By own time", "", *_HEADER]
    lines += [_row(row, total) for row in sorted(rows, key=_own, reverse=True)[:top]]
    lines += ["", "## By cumulative time", "", *_HEADER]
    lines += [_row(row, total) for row in sorted(rows, key=_cumulative, reverse=True)[:top]]
    return lines


def _own(row: tuple) -> float:
    return float(row[2])


def _cumulative(row: tuple) -> float:
    return float(row[3])


def _row(row: tuple, total: float) -> str:
    (file, line, name), calls, own, cumulative = row
    where = name if file == "~" else f"{_short(file)}:{line} {name}"
    return f"| {own:.3f} | {own / total:.1%} | {cumulative:.3f} | {calls} | `{where}` |"


def memory_table(snapshot: tracemalloc.Snapshot, peak: int, top: int) -> list[str]:
    """The ``top`` source lines by memory still allocated at the end, and the peak while running."""
    lines = [
        "## Python allocations (tracemalloc)",
        "",
        f"Peak traced: {peak / 2**20:.1f} MiB. Still allocated at the end, by line:",
        "",
        "| MiB | blocks | line |",
        "| --- | --- | --- |",
    ]
    for entry in snapshot.statistics("lineno")[:top]:
        frame = entry.traceback[0]
        lines.append(f"| {entry.size / 2**20:.2f} | {entry.count} | `{_short(frame.filename)}:{frame.lineno}` |")
    return lines


def _short(file: str) -> str:
    """``file`` relative to the working folder when it lies inside it."""
    try:
        return str(Path(file).resolve().relative_to(Path.cwd().resolve()))
    except (OSError, ValueError):
        return file
