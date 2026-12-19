#!/usr/bin/env python3
"""Compare TREC-format runs with the baseline named in a suite's protocol.

    compare_runs.py <suite> <run>... [--confirm] [--json FILE]

Each run is named by its file name without the extension. Without
``--confirm`` the runs are scored on the dev qrels, and the report says
whether the protocol is locked (``protocol.py``); unlocked results are
exploratory. With ``--confirm`` the runs are scored on the confirm qrels:
the lock must be intact, every confirm run is counted in ``confirm-runs.jsonl``
next to those qrels, and no per-query detail is printed. ``--confirm`` is
for your own terminal: it refuses to run in a process that Claude Code started.

Needs ``ir_measures`` and ``scipy`` (``uv run python compare_runs.py ...``).
The primary measure gets an interval, a test and Holm's adjustment over the
systems; the other measures are descriptive.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_report  # noqa: E402
from paired_stats import compare, holm, seed_for  # noqa: E402
from protocol_files import (
    LockState,
    ProtocolError,
    digest,
    load_protocol,
    lock_state,
    refuse_inside_claude_code,
    resolve,
)  # noqa: E402
from run_metrics import judged_measure, load_qrels, relevance_threshold, score_run  # noqa: E402

CONFIRM_LOG = "confirm-runs.jsonl"  # next to the confirm qrels


def decide(diff: float, adjusted_p: float, protocol: dict[str, Any]) -> str:
    """The protocol's rule: significant after adjustment, and at least the smallest difference that matters."""
    if not (adjusted_p < protocol["alpha"] and abs(diff) >= protocol["min_effect"]):  # NaN fails both
        return "no decision"
    return "better" if diff > 0 else "worse"


def evaluate(protocol: dict[str, Any], qrels_path: Path, runs: dict[str, Path]) -> dict[str, Any]:
    """Score every run and compare each with the baseline on the primary measure."""
    primary, baseline = protocol["primary"], protocol["baseline"]
    judged = judged_measure(primary)
    measures = protocol["measures"] + ([judged] if judged and judged not in protocol["measures"] else [])
    qrels = load_qrels(qrels_path, relevance_threshold(primary))
    if len(qrels.query_ids) < 2:
        raise ProtocolError(f"{qrels_path.name}: a comparison needs at least two judged queries")
    scores = {name: score_run(qrels, path, measures) for name, path in runs.items()}
    for name, run in scores.items():
        if run.missing == len(qrels.query_ids):  # a run for another split, say: every query would score zero
            raise ProtocolError(
                f"{name}: none of its queries ({run.extra}) is among the {run.missing} judged in {qrels_path.name};"
                " is it a run for another split?"
            )

    others = [name for name in runs if name != baseline]
    base = [scores[baseline].values[primary][query] for query in qrels.query_ids]
    pairs = {}
    for name in others:
        system = [scores[name].values[primary][query] for query in qrels.query_ids]
        seed = seed_for("compare-runs", primary, baseline, name)
        pairs[name] = compare(system, base, alpha=protocol["alpha"], test=protocol["test"], seed=seed)

    adjusted = dict(zip(others, holm([pairs[name].p_value for name in others])))
    decisions = {name: decide(pairs[name].mean_diff, adjusted[name], protocol) for name in others}
    losses = {name: _largest_losses(scores[name].values[primary], scores[baseline].values[primary]) for name in others}
    return {
        "qrels": qrels,
        "measures": measures,
        "scores": scores,
        "pairs": pairs,
        "adjusted": adjusted,
        "decisions": decisions,
        "losses": losses,
    }


def _largest_losses(system: dict[str, float], baseline: dict[str, float], count: int = 5) -> list[tuple[str, float]]:
    """The queries where the system loses most to the baseline."""
    diffs = sorted((system[query] - baseline[query], query) for query in system)
    return [(query, diff) for diff, query in diffs[:count] if diff < 0]


def count_confirm_run(qrels_path: Path, state: LockState, runs: dict[str, Path]) -> int:
    """Append this confirm run to the log next to the confirm qrels; return its number under this lock."""
    log = qrels_path.parent / CONFIRM_LOG
    earlier = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    try:
        number = 1 + sum(json.loads(line).get("locked_at") == state.locked_at for line in earlier if line.strip())
    except (ValueError, AttributeError) as exc:
        raise ProtocolError(f"{log} cannot be read ({exc}); restore it from a backup before confirming") from exc

    hashes = {name: digest(path) for name, path in runs.items()}
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "locked_at": state.locked_at, "runs": hashes}
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)  # never append through a link
    with os.fdopen(os.open(log, flags, 0o644), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    return number


def read_arguments() -> tuple[argparse.Namespace, dict[str, Any], dict[str, Path]]:
    """The command line, the protocol and the runs by name; exit with a reason when they do not fit together."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("suite", type=Path)
    parser.add_argument("runs", type=Path, nargs="+", help="TREC-format run files")
    parser.add_argument("--confirm", action="store_true", help="score on the confirm qrels (needs an intact lock)")
    parser.add_argument("--json", type=Path, help="also write the numbers to this file")
    args = parser.parse_args()

    try:
        if args.confirm:
            refuse_inside_claude_code("scoring on the confirm split")
        protocol = load_protocol(args.suite)
    except ProtocolError as exc:
        sys.exit(str(exc))
    runs = {path.stem: path for path in args.runs}
    unreadable = [str(path) for path in args.runs if not path.is_file()]
    if unreadable or len(runs) != len(args.runs):
        sys.exit(f"run files must exist and have different names: {', '.join(unreadable) or 'two runs share a name'}")
    if protocol["baseline"] not in runs or len(runs) < 2:
        sys.exit(f"give the baseline run ({protocol['baseline']}) and at least one run to compare with it")
    if args.json:
        _check_output(args.json, args.suite, protocol)  # before a confirm run is counted
    return args, protocol, runs


def _check_output(path: Path, suite: Path, protocol: dict[str, Any]) -> None:
    """Exit unless ``path`` is a new file in an existing folder, and not the confirm runs' log."""
    if path.exists() or path.is_symlink():
        sys.exit(f"{path} exists; give a new file for --json")
    if not path.parent.is_dir():
        sys.exit(f"{path.parent} is not an existing folder; create it or give another file for --json")
    if protocol.get("confirm") and path.name.casefold() == CONFIRM_LOG.casefold():
        # Compared without case: where the file system ignores it, Confirm-runs.jsonl is the log.
        try:
            reserved = os.path.samefile(path.parent, resolve(suite, protocol["confirm"]["qrels"]).parent)
        except OSError:
            reserved = False  # the confirm folder is not here, so this is another folder
        if reserved:
            sys.exit(f"{path} is where confirm runs are counted; give another file for --json")


def main() -> None:
    args, protocol, runs = read_arguments()
    state = lock_state(args.suite, protocol, confirm=args.confirm)
    split = "confirm" if args.confirm else "dev"
    if args.confirm and not (state.intact and protocol.get("confirm")):
        sys.exit("--confirm needs a confirm split and an intact lock: see protocol.py status <suite> --confirm")
    qrels_path = resolve(args.suite, protocol[split]["qrels"])

    try:
        result = evaluate(protocol, qrels_path, runs)
    except (ProtocolError, ValueError) as exc:
        sys.exit(str(exc))
    try:
        number = count_confirm_run(qrels_path, state, runs) if args.confirm else 0
    except OSError as exc:  # a link at the log's name, for one: it is never written through
        sys.exit(f"cannot record the confirm run in {exc.filename}: {exc.strerror}")
    except ProtocolError as exc:
        sys.exit(str(exc))
    mode = compare_report.mode_line(state, confirm_number=number)
    print(compare_report.render(args.suite.name, mode, protocol, qrels_path.name, result, detail=not args.confirm))
    if args.json:
        report = compare_report.as_json(mode, protocol, result, qrels_path.name)
        try:
            with open(args.json, "x", encoding="utf-8") as handle:  # never truncates, nor writes through a link
                handle.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
        except FileExistsError:
            sys.exit(f"{args.json} appeared while scoring; the numbers above were not written")


if __name__ == "__main__":
    main()
