"""A small evaluation suite on disk, shared by the tests of the evaluation scripts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.support import EVALUATION_SCRIPTS

PROTOCOL = {
    "primary": "nDCG@10",
    "measures": ["nDCG@10", "RR@10"],
    "baseline": "bm25",
    "alpha": 0.05,
    "min_effect": 0.01,
    "test": "randomization",
    "dev": {"qrels": "dev.qrels"},
    "confirm": {"qrels": "../holdout/confirm.qrels"},
    "frozen": ["queries.tsv"],
}
QUERIES = [f"q{number}" for number in range(1, 13)]


def make_suite(root: Path, **changes: object) -> Path:
    """A suite folder with every file the protocol names, and the confirm qrels outside it."""
    suite = root / "suite"
    (root / "holdout").mkdir()
    suite.mkdir()
    judgements = "".join(f"{query} 0 good-{query} 1\n{query} 0 bad-{query} 0\n" for query in QUERIES)

    (suite / "protocol.json").write_text(json.dumps({**PROTOCOL, **changes}), encoding="utf-8")
    (suite / "protocol.md").write_text("Compare dense retrieval with BM25.\n", encoding="utf-8")
    (suite / "dev.qrels").write_text(judgements, encoding="utf-8")
    (suite / "queries.tsv").write_text("q1\ta query\n", encoding="utf-8")
    (root / "holdout" / "confirm.qrels").write_text(judgements, encoding="utf-8")
    return suite


def write_run(path: Path, first_ranked: dict[str, str]) -> Path:
    """A TREC run that ranks ``good`` or ``bad`` first for each query given, and answers no other query."""
    lines = []
    for query, first in first_ranked.items():
        second = "bad" if first == "good" else "good"
        lines += [f"{query} Q0 {first}-{query} 1 2.0 run", f"{query} Q0 {second}-{query} 2 1.0 run"]

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run_script(name: str, *args: object, inside_claude_code: bool = False) -> subprocess.CompletedProcess:
    """Run one of the evaluation scripts as the user does in a terminal, or as Claude Code starts it."""
    command = [sys.executable, "-I", str(EVALUATION_SCRIPTS / name), *map(str, args)]
    environment = {key: value for key, value in os.environ.items() if key != "CLAUDECODE"}
    if inside_claude_code:
        environment["CLAUDECODE"] = "1"
    return subprocess.run(command, capture_output=True, text=True, timeout=120, env=environment)
