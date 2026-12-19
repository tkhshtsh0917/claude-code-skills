#!/usr/bin/env python3
"""Compare two timing files made by ``measure.py`` and say whether the later version is faster.

    compare_timings.py BEFORE.json AFTER.json [--json NEW_FILE]

The rule comes from the first file, where it was set before measuring: "faster" needs the
whole 95% interval of after/before to lie below ``1 - min_improvement``. An interval
wholly above 1 is "slower"; anything else is "no decision", which is not "the same".

It refuses files from different machines, files that do not say which machine and GPUs they
were measured on, and files timed in different ways, and warns about what weakens the
comparison. It reads only; ``--json`` writes a new file and never replaces one.

Run with ``python3 -I`` (Python 3.9+, standard library only).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves the script's folder out

from timing_files import TimingError, load, refuse_links  # noqa: E402
from timing_notes import (  # noqa: E402
    refusals,
    remeasured,  # noqa: E402
    warnings,
)
from timing_stats import LEVEL, decide, ratio  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--json", type=Path, help="also write the result to this new file")
    args = parser.parse_args()

    try:
        if args.json and (args.json.exists() or args.json.is_symlink()):
            raise TimingError(f"{args.json} exists; give a new file for --json")
        if args.json:
            refuse_links(args.json.parent)
        result = compare(load(args.before), load(args.after))
        result["warnings"] += remeasured(args.before, args.after)
    except TimingError as exc:
        sys.exit(f"error: {exc}")

    print(render(result))
    if args.json:
        with open(args.json, "x", encoding="utf-8") as handle:
            handle.write(json.dumps(result, indent=2, allow_nan=False) + "\n")


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """The comparison of two loaded timing files.

    Raises:
        TimingError: The files cannot be compared at all.
    """
    stops = refusals(before, after)
    if stops:
        raise TimingError("; ".join(stops))

    found = ratio(_seconds(before), _seconds(after))
    return {
        "before": _side(before),
        "after": _side(after),
        "min_improvement": before["min_improvement"],
        "interleaved": bool(before.get("pair")) and before.get("pair") == after.get("pair"),
        "ratio": {"value": found.value, "low": found.low, "high": found.high, "level": LEVEL},
        "decision": decide(found, before["min_improvement"]),
        "warnings": warnings(before, after),
    }


def _seconds(record: dict[str, Any]) -> list[float]:
    return [float(run["seconds"]) for run in record["runs"]]


def _side(record: dict[str, Any]) -> dict[str, Any]:
    seconds = _seconds(record)
    memory = [run["peak_rss_bytes"] for run in record["runs"] if isinstance(run.get("peak_rss_bytes"), int)]
    return {
        "name": record.get("name"),
        "command": record.get("command"),
        "runs": len(seconds),
        "median_seconds": statistics.median(seconds),
        "min_seconds": min(seconds),
        "max_seconds": max(seconds),
        "median_peak_rss_bytes": statistics.median(memory) if memory else None,
        "git": record["environment"].get("git"),
    }


def render(result: dict[str, Any]) -> str:
    found, limit = result["ratio"], 1 - result["min_improvement"]
    lines = [
        f"# Timing comparison: {result['before']['name']} -> {result['after']['name']}",
        "",
        f"- Rule, set with the first measurement: faster if the {found['level']:.0%} interval of after/before"
        f" lies below {limit:.3f}",
        f"- Measured {'in alternating order' if result['interleaved'] else 'separately'}",
        *[f"- Warning: {warning}" for warning in result["warnings"]],
        "",
        "| | runs | median s | min s | max s | median peak memory MiB |",
        "| --- | --- | --- | --- | --- | --- |",
        *[_row(label, result[label]) for label in ("before", "after")],
        "",
        f"- after/before of the medians: {found['value']:.3f}, interval [{found['low']:.3f}, {found['high']:.3f}]",
        f"- Decision: {result['decision']}",
    ]
    return "\n".join(lines)


def _row(label: str, side: dict[str, Any]) -> str:
    memory = side["median_peak_rss_bytes"]
    shown = "n/a" if memory is None else f"{memory / 2**20:.1f}"
    return (
        f"| {label} | {side['runs']} | {side['median_seconds']:.4f} | {side['min_seconds']:.4f}"
        f" | {side['max_seconds']:.4f} | {shown} |"
    )


if __name__ == "__main__":
    main()
