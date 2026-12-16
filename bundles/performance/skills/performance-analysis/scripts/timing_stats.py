"""Compare two sets of timings: the ratio of their medians, its interval and the decision (see ``compare_timings.py``)."""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass

RESAMPLES = 9999
LEVEL = 0.95
MIN_RUNS = 5  # below this a bootstrap interval of a median says nothing
FEW_RUNS = 10
_SEED = 20261217  # fixed, so the same files always give the same interval


@dataclass(frozen=True)
class Ratio:
    """``after / before`` of the median seconds, with its bootstrap interval; below 1 means faster."""

    value: float
    low: float
    high: float


def ratio(before: list[float], after: list[float]) -> Ratio:
    """The ratio of the medians, with a percentile bootstrap interval.

    The two sets are resampled separately: the runs are not paired, even when they were
    measured in alternating order. Timings have a long upper tail, hence medians.
    """
    generator = random.Random(_SEED)
    draws = sorted(_resampled_median(after, generator) / _resampled_median(before, generator) for _ in range(RESAMPLES))

    tail = (1 - LEVEL) / 2
    low = draws[int(tail * (RESAMPLES + 1)) - 1]
    high = draws[int((1 - tail) * (RESAMPLES + 1)) - 1]
    return Ratio(statistics.median(after) / statistics.median(before), low, high)


def _resampled_median(values: list[float], generator: random.Random) -> float:
    return statistics.median(generator.choices(values, k=len(values)))


def decide(found: Ratio, min_improvement: float) -> str:
    """``faster`` only if the whole interval clears the improvement set in advance; ``slower`` if it lies above 1."""
    if found.high < 1 - min_improvement:
        return "faster"
    if found.low > 1:
        return "slower"
    return "no decision"
