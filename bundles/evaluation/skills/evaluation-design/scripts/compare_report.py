"""Render the result of ``compare_runs.py`` as Markdown and as JSON."""

from __future__ import annotations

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
        f"- Qrels: {qrels_name}, {len(qrels.query_ids)} queries ({qrels.without_relevant} without a relevant document)"
    )
    lines.append(f"- Primary measure: {protocol['primary']}; baseline: {protocol['baseline']}; {rule}")
    if len(qrels.query_ids) < FEW_QUERIES:
        lines.append(
            f"- Only {len(qrels.query_ids)} queries: the test cannot reach small p-values and the interval is"
            " unreliable; treat any decision as exploratory"
        )

    lines += ["", "## Measures", "", *_measure_table(result)]
    lines += ["", f"## {protocol['primary']} against {protocol['baseline']}", "", *_comparison_table(protocol, result)]
    if detail and any(result["losses"].values()):
        lines += ["", "## Largest losses to the baseline", ""]
        for name, losses in result["losses"].items():
            listed = ", ".join(f"{query} ({diff:+.3f})" for query, diff in losses)
            lines.append(f"- {name}: {listed or 'none'}")
    lines += ["", "The other measures are descriptive: they have no test and no adjustment."]
    return "\n".join(lines)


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
        tail = f"{pair.p_value:.4f} | {result['adjusted'][name]:.4f} | {record} | {result['decisions'][name]}"
        rows.append(f"| {name} | {pair.mean_diff:+.4f} | {span} | {tail} |")
    return rows


def as_json(mode: str, protocol: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """The same numbers for other programs, without per-query values."""
    systems = {
        name: {measure: scores.mean(measure) for measure in result["measures"]}
        for name, scores in result["scores"].items()
    }
    comparisons = {
        name: {**vars(pair), "p_adjusted": result["adjusted"][name], "decision": result["decisions"][name]}
        for name, pair in result["pairs"].items()
    }
    return {
        "mode": mode,
        "primary": protocol["primary"],
        "baseline": protocol["baseline"],
        "systems": systems,
        "comparisons": comparisons,
    }
