#!/usr/bin/env python3
"""Measure a model judge against human labels, and estimate a mean with the judge's help.

    judge_agreement.py <labelled.csv> <unlabelled.csv> [--alpha 0.05] [--json FILE]

``labelled.csv`` has the columns ``item,human,judge``: items that people labelled
and the judge labelled too. ``unlabelled.csv`` has ``item,judge``: other items of
the same population, labelled by the judge only. A label is a number: 0 or 1 for a
yes/no criterion, or a score, such as one query's nDCG computed from human and from
judge relevance labels, or one item's difference between two systems.

The labelled items must be a random sample of the population, and labels used to
tune the judge's prompt must not be reused here: either breaks the correction.
For yes/no labels the report gives the confusion counts, agreement and both error
rates with intervals; for every kind it gives the PPI++ estimate (see
``judge_stats.py``) next to the human-only one. Both intervals are normal
approximations; for yes/no labels they are cut to [0, 1]. Needs NumPy and SciPy.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from compare_report import finite  # noqa: E402
from judge_stats import Estimate, confusion, corrected_mean, kappa, wilson  # noqa: E402

MIN_LABELLED = 100  # below this, intervals came out too narrow in simulation


def read_labels(path: Path, columns: tuple[str, ...]) -> dict[str, tuple[float, ...]]:
    """Map each item to its labels in ``columns``; refuse missing columns, repeated items and non-numbers."""
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    missing = [c for c in ("item", *columns) if rows and c not in rows[0]]
    if not rows or missing:
        raise ValueError(f"{path}: needs the columns item,{','.join(columns)} and at least one row")

    labels: dict[str, tuple[float, ...]] = {}
    for number, row in enumerate(rows, start=2):
        if row["item"] in labels:
            raise ValueError(f"{path}:{number}: item {row['item']} appears twice")
        try:
            values = tuple(float(row[c]) for c in columns)
        except (TypeError, ValueError):
            values = (math.nan,)
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"{path}:{number}: labels must be finite numbers")
        labels[row["item"]] = values
    return labels


def analyse(labelled: Mapping[str, Sequence[float]], unlabelled: Mapping[str, Sequence[float]], alpha: float) -> dict:
    """Everything the report shows, as plain values."""
    shared = sorted(set(labelled) & set(unlabelled))
    if shared:
        raise ValueError(f"{len(shared)} items are in both files (first: {shared[0]}); the samples must be separate")
    if len(labelled) < 2 or len(unlabelled) < 2:
        raise ValueError("each file needs at least two items")

    human = np.array([v[0] for v in labelled.values()])
    judged = np.array([v[1] for v in labelled.values()])
    others = np.array([v[0] for v in unlabelled.values()])
    result: dict[str, Any] = {"labelled": len(human), "unlabelled": len(others), "alpha": alpha, "notes": []}

    yes_no = set(np.unique(np.concatenate([human, judged, others]))) <= {0.0, 1.0}
    if yes_no:
        counts = confusion(human, judged)
        agree = counts["both yes"] + counts["both no"]
        result["confusion"] = counts
        result["agreement"] = vars(wilson(agree, len(human), alpha))
        result["false_positive_rate"] = vars(wilson(counts["judge yes, human no"], int(np.sum(human == 0)), alpha))
        result["false_negative_rate"] = vars(wilson(counts["judge no, human yes"], int(np.sum(human == 1)), alpha))
        result["kappa"] = kappa(counts)

    estimate = corrected_mean(human, judged, others, alpha)
    result.update(ppi=_shown(estimate.ppi, yes_no), human_only=_shown(estimate.classical, yes_no))
    result["weight"] = estimate.weight
    result.update(correlation=estimate.correlation, width_ratio=estimate.width_ratio)
    if len(human) < MIN_LABELLED:
        result["notes"].append(
            f"only {len(human)} labelled items; below {MIN_LABELLED} the intervals can be too narrow"
        )
    if np.all(human == human[0]):
        result["notes"].append("every human label is the same; the intervals say nothing about the uncertainty")
    elif estimate.weight == 0.0:
        result["notes"].append("the judge does not track the human labels; the estimate is the human-only one")
    return result


def _shown(estimate: Estimate, proportion: bool) -> dict[str, float]:
    """An estimate as plain values; a proportion's interval is cut to [0, 1]."""
    values = vars(estimate)
    return {**values, "low": max(values["low"], 0.0), "high": min(values["high"], 1.0)} if proportion else dict(values)


def report(result: dict) -> str:
    """The result as text: sizes, agreement for yes/no labels, then the two estimates."""
    level = f"{100 * (1 - result['alpha']):g}%"
    lines = [f"labelled items: {result['labelled']}, judge-only items: {result['unlabelled']}"]
    if "confusion" in result:
        lines.append("confusion: " + ", ".join(f"{k} {v}" for k, v in result["confusion"].items()))
        for name in ("agreement", "false_positive_rate", "false_negative_rate"):
            share = result[name]
            lines.append(
                f"{name.replace('_', ' ')}: {share['value']:.3f} ({level} {share['low']:.3f} to {share['high']:.3f})"
            )
        lines.append(f"kappa (for reference): {result['kappa']:.3f}")

    for name, label in (("ppi", "with the judge (PPI++)"), ("human_only", "human labels only")):
        value = result[name]
        lines.append(f"mean {label}: {value['value']:.4f} ({level} {value['low']:.4f} to {value['high']:.4f})")
    lines.append(f"weight λ: {result['weight']:.3f}, correlation: {result['correlation']:.3f}")
    lines.append(f"interval width with the judge / without: {result['width_ratio']:.3f}")
    return "\n".join(lines + [f"note: {note}" for note in result["notes"]])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("labelled", type=Path, help="CSV with item,human,judge")
    parser.add_argument("unlabelled", type=Path, help="CSV with item,judge")
    parser.add_argument("--alpha", type=float, default=0.05, help="1 minus the interval's level (default 0.05)")
    parser.add_argument("--json", type=Path, help="also write the result to this new file")
    args = parser.parse_args()
    if not 0 < args.alpha < 1:
        parser.error("--alpha must be between 0 and 1")

    try:
        labelled = read_labels(args.labelled, ("human", "judge"))
        result = analyse(labelled, read_labels(args.unlabelled, ("judge",)), args.alpha)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    print(report(result))
    if args.json:
        try:
            with args.json.open("x", encoding="utf-8") as handle:  # never replace an earlier result
                json.dump(finite(result), handle, indent=2, allow_nan=False)  # undefined values as null
        except FileExistsError:
            sys.exit(f"{args.json} exists; give a new file for --json")


if __name__ == "__main__":
    main()
