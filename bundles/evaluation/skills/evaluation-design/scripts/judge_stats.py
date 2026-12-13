"""How far a model judge's labels can stand in for human ones (see ``judge_agreement.py``).

The estimate is prediction-powered inference with a tuned weight (PPI++; Angelopoulos,
Duchi and Zrnic, arXiv 2311.01453), specialised to a mean: the judge's mean over many
items, corrected by the human-minus-judge gap measured on the few items people labelled.
The weight λ is the plug-in estimate of the variance-minimising one, clipped to [0, 1]:
0 falls back to the human labels alone, 1 is the original PPI. The interval is the normal
approximation, valid only as the samples grow; there is no finite-sample guarantee.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass(frozen=True)
class Estimate:
    value: float
    low: float
    high: float


@dataclass(frozen=True)
class Corrected:
    """The judge-assisted estimate next to the human-only one."""

    ppi: Estimate
    classical: Estimate
    weight: float  # λ after clipping
    correlation: float  # between human and judge labels on the labelled items
    width_ratio: float  # PPI++ interval width over the human-only one; below 1 means the judge helped


def corrected_mean(human: np.ndarray, judged: np.ndarray, unlabelled: np.ndarray, alpha: float) -> Corrected:
    """PPI++ mean of the human labels, using the judge's labels on both samples.

    ``human`` and ``judged`` are the same items (people labelled them, the judge too);
    ``unlabelled`` holds the judge's labels on other items from the same population.
    """
    n, big_n = len(human), len(unlabelled)
    pooled = np.concatenate([judged, unlabelled])
    spread = pooled.var(ddof=1)
    covariance = np.cov(human, judged, ddof=1)[0, 1]
    weight = float(np.clip(covariance / ((1 + n / big_n) * spread), 0.0, 1.0)) if spread > 0 else 0.0

    value = human.mean() + weight * (unlabelled.mean() - judged.mean())
    variance = weight**2 * unlabelled.var(ddof=1) / big_n + (human - weight * judged).var(ddof=1) / n
    classical_sd = human.std(ddof=1) / np.sqrt(n)
    z = stats.norm.ppf(1 - alpha / 2)

    ppi = Estimate(float(value), float(value - z * np.sqrt(variance)), float(value + z * np.sqrt(variance)))
    classical = Estimate(
        float(human.mean()), float(human.mean() - z * classical_sd), float(human.mean() + z * classical_sd)
    )
    both_vary = human.std() > 0 and judged.std() > 0
    correlation = float(np.corrcoef(human, judged)[0, 1]) if both_vary else 0.0
    ratio = float(np.sqrt(variance) / classical_sd) if classical_sd > 0 else float("nan")
    return Corrected(ppi, classical, weight, correlation, ratio)


def wilson(successes: int, total: int, alpha: float) -> Estimate:
    """A proportion with its Wilson score interval, which stays inside [0, 1] for small counts."""
    if total == 0:
        return Estimate(float("nan"), float("nan"), float("nan"))
    z = stats.norm.ppf(1 - alpha / 2)
    share = successes / total
    centre = (share + z**2 / (2 * total)) / (1 + z**2 / total)
    half = z * np.sqrt(share * (1 - share) / total + z**2 / (4 * total**2)) / (1 + z**2 / total)
    return Estimate(share, float(centre - half), float(centre + half))


def confusion(human: np.ndarray, judged: np.ndarray) -> dict[str, int]:
    """Counts of the four outcomes for yes/no labels (1 = yes), with the human label as the reference."""
    return {
        "both yes": int(np.sum((human == 1) & (judged == 1))),
        "both no": int(np.sum((human == 0) & (judged == 0))),
        "judge yes, human no": int(np.sum((human == 0) & (judged == 1))),
        "judge no, human yes": int(np.sum((human == 1) & (judged == 0))),
    }


def kappa(counts: dict[str, int]) -> float:
    """Cohen's kappa from the confusion counts; hard to read when one label is rare, so only for reference."""
    total = sum(counts.values())
    observed = (counts["both yes"] + counts["both no"]) / total
    human_yes = (counts["both yes"] + counts["judge no, human yes"]) / total
    judge_yes = (counts["both yes"] + counts["judge yes, human no"]) / total
    expected = human_yes * judge_yes + (1 - human_yes) * (1 - judge_yes)
    return float((observed - expected) / (1 - expected)) if expected < 1 else float("nan")
