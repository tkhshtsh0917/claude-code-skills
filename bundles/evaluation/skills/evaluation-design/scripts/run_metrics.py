"""Per-query measure values of TREC-format runs, computed by ``ir_measures`` (see ``compare_runs.py``)."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ir_measures

MEASURE = re.compile(r"(?P<name>[A-Za-z_]\w*)(?:\((?P<arguments>[^()]*)\))?(?:@(?P<cutoff>\d+))?$")


@dataclass(frozen=True)
class Qrels:
    """Relevance judgements and the queries that every run is scored on."""

    rows: list
    query_ids: list[str]
    without_relevant: int


@dataclass(frozen=True)
class RunScores:
    """One run: ``values[measure][query]``, and how many of its queries do not line up with the qrels."""

    values: dict[str, dict[str, float]]
    missing: int
    extra: int

    def mean(self, measure: str) -> float:
        scores = self.values[measure]
        return sum(scores.values()) / len(scores) if scores else 0.0


def parse_measure(text: str) -> Any:
    """Turn ``nDCG@10`` or ``AP(rel=2)@100`` into a measure.

    ``ir_measures.parse_measure`` (0.4.3) fails on Python 3.14, where ``ast.Num`` is gone, so the
    text is taken apart here and the measure is built from the library's own objects.
    """
    match = MEASURE.match(text.strip())
    base = getattr(ir_measures, match.group("name"), None) if match else None
    if match is None or not isinstance(base, ir_measures.Measure):
        raise ValueError(f"unknown measure {text!r}: write it like nDCG@10, R@100 or AP(rel=2)")

    try:
        call = ast.parse(f"measure({match.group('arguments') or ''})", mode="eval").body
        if not isinstance(call, ast.Call) or call.args:
            raise ValueError("arguments must be given by name")
        arguments = {keyword.arg: ast.literal_eval(keyword.value) for keyword in call.keywords if keyword.arg}
        measure = base(**arguments) if arguments else base
        return measure @ int(match.group("cutoff")) if match.group("cutoff") else measure
    except (SyntaxError, ValueError, TypeError) as exc:
        raise ValueError(f"cannot read measure {text!r}: {exc}") from exc


def relevance_threshold(primary: str) -> int:
    """The label from which the primary measure counts a document as relevant (``rel=``, else 1)."""
    return int(parse_measure(primary).params.get("rel", 1))


def judged_measure(primary: str) -> str | None:
    """``Judged@k`` for the cutoff of the primary measure: the share of the top k that has a judgement."""
    cutoff = re.search(r"@(\d+)$", primary)
    return f"Judged@{cutoff.group(1)}" if cutoff else None


def load_qrels(path: Path, relevant_from: int = 1) -> Qrels:
    """Read TREC qrels. Every judged query counts, including those without a relevant document.

    A document is relevant from label ``relevant_from`` on, as the primary measure counts it.
    """
    rows = list(ir_measures.read_trec_qrels(str(path)))
    query_ids = sorted({row.query_id for row in rows})
    with_relevant = {row.query_id for row in rows if row.relevance >= relevant_from}
    return Qrels(rows, query_ids, len(query_ids) - len(with_relevant))


def score_run(qrels: Qrels, run_path: Path, measures: list[str]) -> RunScores:
    """Score one run on every query of the qrels; a query the run does not answer scores zero."""
    run = list(ir_measures.read_trec_run(str(run_path)))
    answered = {row.query_id for row in run}
    values = {measure: {query: 0.0 for query in qrels.query_ids} for measure in measures}

    parsed = {str(parse_measure(measure)): measure for measure in measures}
    if len(parsed) != len(measures):
        raise ValueError(f"two of the measures {', '.join(measures)} name the same measure; list each once")
    for result in ir_measures.iter_calc([parse_measure(measure) for measure in measures], qrels.rows, run):
        if result.query_id in values[parsed[str(result.measure)]]:
            values[parsed[str(result.measure)]][result.query_id] = float(result.value)

    judged = set(qrels.query_ids)
    return RunScores(values, len(judged - answered), len(answered - judged))
