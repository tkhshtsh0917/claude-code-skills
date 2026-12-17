"""Paired comparison of two systems over the same queries, computed by SciPy (see ``compare_runs.py``).

The interval is a bootstrap over queries (BCa). The test is the paired
randomization test or the paired t-test; for IR data these agree with each
other, while the Wilcoxon and sign tests can mislead (Smucker, Allan and
Carterette, CIKM 2007), so they are not offered.
"""

from __future__ import annotations

import hashlib
import inspect
import math
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
from scipy import stats

RESAMPLES = 9999
BATCH = 1000  # resamples held in memory at once; SciPy's default holds all of them for every query


@dataclass(frozen=True)
class Comparison:
    """System minus baseline on one measure."""

    mean_diff: float
    ci_low: float
    ci_high: float
    p_value: float
    wins: int
    losses: int
    ties: int
    note: str = ""  # why the locked test gave no p-value, when it did not


def seed_for(*parts: str) -> int:
    """A seed that depends only on what is compared, so the same comparison gives the same numbers."""
    return int(hashlib.sha256(":".join(parts).encode()).hexdigest()[:8], 16)


def compare(system: list[float], baseline: list[float], *, alpha: float, test: str, seed: int) -> Comparison:
    """Compare per-query scores given in the same query order (at least two queries)."""
    if len(system) != len(baseline) or len(system) < 2:
        raise ValueError("a comparison needs the same queries for both systems, and at least two")
    diffs = np.asarray(system, dtype=float) - np.asarray(baseline, dtype=float)
    mean = float(diffs.mean())
    counts = (int((diffs > 0).sum()), int((diffs < 0).sum()), int((diffs == 0).sum()))

    if np.ptp(diffs) == 0:
        # Every query differs by the same amount: there is no spread for an interval, so it is the
        # point itself. The t statistic is undefined; the locked test is not swapped for another.
        if test == "t" and mean != 0:
            note = "the t test is undefined: every query differs by the same amount"
            return Comparison(mean, mean, mean, float("nan"), *counts, note=note)
        p_value = 1.0 if mean == 0 else _randomization(diffs, seed)
        return Comparison(mean, mean, mean, p_value, *counts)

    interval = _seeded(
        stats.bootstrap, (diffs,), np.mean, seed=seed, confidence_level=1 - alpha, n_resamples=RESAMPLES, batch=BATCH
    )
    p_value = float(stats.ttest_1samp(diffs, 0.0).pvalue) if test == "t" else _randomization(diffs, seed)
    low, high = interval.confidence_interval
    return Comparison(mean, float(low), float(high), p_value, *counts)


def _randomization(diffs: np.ndarray, seed: int) -> float:
    """Two-sided paired randomization test: flip the sign of each query's difference."""

    def mean_difference(x: np.ndarray, y: np.ndarray, axis: int) -> np.ndarray:
        return np.mean(x - y, axis=axis)

    pair = (diffs, np.zeros_like(diffs))
    options = {"permutation_type": "samples", "vectorized": True, "n_resamples": RESAMPLES, "batch": BATCH}
    return float(_seeded(stats.permutation_test, pair, mean_difference, seed=seed, **options).pvalue)


def _seeded(function: Callable[..., Any], *args: Any, seed: int, **options: Any) -> Any:
    """Call a SciPy resampling function with a seeded generator (SciPy 1.15 renamed the keyword to ``rng``)."""
    keyword = "rng" if "rng" in inspect.signature(function).parameters else "random_state"
    return function(*args, **{keyword: np.random.default_rng(seed)}, **options)


def holm(p_values: list[float]) -> list[float]:
    """Holm's step-down adjustment for several comparisons, in the order given.

    An undefined p-value (NaN) is taken as larger than every defined one, as R's ``p.adjust``
    does with missing values: it still counts among the comparisons, it cannot raise the others'
    adjusted values, and its own adjusted value stays undefined. The result does not depend on
    the order of the comparisons.
    """
    count = len(p_values)
    defined = sorted((p, index) for index, p in enumerate(p_values) if not math.isnan(p))
    adjusted = [math.nan] * count
    running = 0.0

    for rank, (p_value, index) in enumerate(defined):
        running = max(running, min(1.0, (count - rank) * p_value))
        adjusted[index] = running
    return adjusted
