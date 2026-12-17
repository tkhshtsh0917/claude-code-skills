"""Render the result of ``compare_runs.py`` as Markdown and as JSON."""

from __future__ import annotations

import math
from typing import Any

from protocol_files import LockState


def mode_line(state: LockState, *, confirm_number: int) -> str:
    """Say how far the numbers can be trusted: exploratory, development or confirmation."""
    if confirm_number:
        repeat = "" if confirm_number == 1 else " (the confirm split has been used before under this lock)"
        return f"CONFIRMATION run {confirm_number}, protocol locked at {state.locked_at}{repeat}"
    if not state.locked_at:
        return "exploratory: the protocol is not locked"
    if state.changed:
        return f"exploratory: changed since the lock: {', '.join(state.changed)}"

    revised = f", revised {state.revisions} times" if state.revisions else ""
    return f"development: protocol locked at {state.locked_at}{revised}"


FEW_QUERIES = 10  # below this, a randomization test's smallest p-value is near 0.002 or larger


def render(
    suite: str, mode: str, protocol: dict[str, Any], qrels_name: str, result: dict[str, Any], *, detail: bool
) -> str:
    """The report. ``detail`` adds the per-query losses, which a confirmation run must not show."""
    qrels = result["qrels"]
    rule = (
        f"{protocol['test']} test, alpha {protocol['alpha']}, smallest difference that matters {protocol['min_effect']}"
    )
    lines = [f"# Evaluation: {suite}", "", f"- Mode: {mode}"]
    lines.append(
        f"- Qrels: {qrels_name}, {len(qrels.query_ids)} queries"
        f" ({qrels.without_relevant} without a document {protocol['primary']} counts as relevant)"
    )
    lines.append(f"- Primary measure: {protocol['primary']}; baseline: {protocol['baseline']}; {rule}")
    lines += [f"- {warning}" for warning in warnings(protocol, result)]

    lines += ["", "## Measures", "", *_measure_table(result)]
    lines += ["", f"## {protocol['primary']} against {protocol['baseline']}", "", *_comparison_table(protocol, result)]
    if detail and any(result["losses"].values()):
        lines += ["", "## Largest losses to the baseline", ""]
        for name, losses in result["losses"].items():
            listed = ", ".join(f"{query} ({diff:+.3f})" for query, diff in losses)
            lines.append(f"- {name}: {listed or 'none'}")
    lines += ["", "The other measures are descriptive: they have no test and no adjustment."]
    return "\n".join(lines)


def warnings(protocol: dict[str, Any], result: dict[str, Any]) -> list[str]:
    """What limits the decisions: too few queries, and comparisons the locked test could not decide."""
    found = []
    count = len(result["qrels"].query_ids)
    if count < FEW_QUERIES:
        found.append(
            f"Only {count} queries: the test cannot reach small p-values and the interval is"
            " unreliable; treat any decision as exploratory"
        )
    found += [f"{name}: {pair.note}; no decision" for name, pair in result["pairs"].items() if pair.note]
    return found


def _measure_table(result: dict[str, Any]) -> list[str]:
    """Mean of every measure per system, and the queries each run left unanswered."""
    measures = result["measures"]
    rows = [
        "| system | " + " | ".join(measures) + " | queries not answered |",
        "| --- |" + " ---: |" * (len(measures) + 1),
    ]
    for name, scores in result["scores"].items():
        means = " | ".join(f"{scores.mean(measure):.4f}" for measure in measures)
        rows.append(f"| {name} | {means} | {scores.missing} |")
    return rows


def _comparison_table(protocol: dict[str, Any], result: dict[str, Any]) -> list[str]:
    """Difference from the baseline on the primary measure, with the decision by the protocol's rule."""
    interval = f"{100 * (1 - protocol['alpha']):g}% interval"
    rows = [f"| system | difference | {interval} | p | p (Holm) | wins / losses / ties | decision |"]
    rows.append("| --- | ---: | --- | ---: | ---: | --- | --- |")

    for name, pair in result["pairs"].items():
        span = f"[{pair.ci_low:+.4f}, {pair.ci_high:+.4f}]"
        record = f"{pair.wins} / {pair.losses} / {pair.ties}"
        tail = f"{_p(pair.p_value)} | {_p(result['adjusted'][name])} | {record} | {result['decisions'][name]}"
        rows.append(f"| {name} | {pair.mean_diff:+.4f} | {span} | {tail} |")
    return rows


def _p(value: float) -> str:
    return f"{value:.4f}" if math.isfinite(value) else "undefined"


def as_json(mode: str, protocol: dict[str, Any], result: dict[str, Any], qrels_name: str) -> dict[str, Any]:
    """The same numbers and warnings for other programs, without per-query values; undefined numbers are null."""
    qrels = result["qrels"]
    systems = {
        name: {
            "means": {measure: scores.mean(measure) for measure in result["measures"]},
            "not_answered": scores.missing,
        }
        for name, scores in result["scores"].items()
    }
    comparisons = {
        name: {**vars(pair), "p_adjusted": result["adjusted"][name], "decision": result["decisions"][name]}
        for name, pair in result["pairs"].items()
    }
    return finite(
        {
            "mode": mode,
            "qrels": {"file": qrels_name, "queries": len(qrels.query_ids), "without_relevant": qrels.without_relevant},
            "primary": protocol["primary"],
            "baseline": protocol["baseline"],
            "test": protocol["test"],
            "alpha": protocol["alpha"],
            "min_effect": protocol["min_effect"],
            "warnings": warnings(protocol, result),
            "systems": systems,
            "comparisons": comparisons,
        }
    )


def finite(value: Any) -> Any:
    """``value`` with NaN and infinities replaced by None, which JSON can hold."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(item) for item in value]
    return value
