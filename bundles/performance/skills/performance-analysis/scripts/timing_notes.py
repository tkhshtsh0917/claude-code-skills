"""What stops a comparison of two timing files, and what weakens it (see ``compare_timings.py``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from timing_stats import FEW_RUNS, MIN_RUNS

SPREAD = 1.5  # slowest over fastest run beyond which a side is reported as unsteady


def refusals(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Reasons the two files cannot be compared at all."""
    found = []
    if before["environment"].get("machine_id") != after["environment"].get("machine_id"):
        found.append("the two files were measured on different machines")
    if before["environment"].get("gpu") != after["environment"].get("gpu"):
        found.append("the two files were measured with different GPUs or drivers")
    if before["mode"] != after["mode"]:
        found.append("one file holds wall time and the other the time the command reported")

    short = [record.get("name") for record in (before, after) if len(record["runs"]) < MIN_RUNS]
    if short:
        found.append(f"fewer than {MIN_RUNS} runs in {', '.join(map(str, short))}: no interval can be given")
    return found


def warnings(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """What a reader must know before trusting the decision."""
    found = []
    paired = bool(before.get("pair")) and before.get("pair") == after.get("pair")
    if not paired:
        found.append(
            f"measured {_gap(before, after)} apart, not in alternating order: a machine that was busier or"
            " warmer at one time moves the ratio; measure both with 'measure.py pair' where they can run side by side"
        )

    if not paired and before["environment"].get("tmpdir_id") != after["environment"].get("tmpdir_id"):
        found.append(
            "the two measurements had different temporary folders, as when one ran inside Claude Code's sandbox"
            " and the other outside it, or in another session: measure both the same way"
        )

    for record in (before, after):
        seconds = [float(run["seconds"]) for run in record["runs"]]
        if max(seconds) > SPREAD * min(seconds):
            found.append(
                f"the runs of {record.get('name')} spread widely (slowest {max(seconds) / min(seconds):.1f}x the"
                " fastest): another load on the machine, perhaps; the ratio is uncertain, so measure again when it is idle"
            )

    few = min(len(before["runs"]), len(after["runs"]))
    if few < FEW_RUNS:
        found.append(f"only {few} runs on one side: the interval is rough")
    if before["min_improvement"] != after["min_improvement"]:
        found.append("the files name different improvements; the first file's rule is used")

    found += _code_notes(before, after, paired)
    if before["environment"].get("packages") != after["environment"].get("packages"):
        found.append("the recorded package versions differ between the two measurements")
    return found


def _code_notes(before: dict[str, Any], after: dict[str, Any], paired: bool) -> list[str]:
    found = []
    states = [record["environment"].get("git") for record in (before, after)]
    if any(state and state.get("dirty") for state in states):
        found.append("uncommitted changes were present: the commit does not identify the measured code")

    same_commit = states[0] and states[1] and states[0].get("commit") == states[1].get("commit")
    clean = not any(state.get("dirty") for state in states if state)
    if same_commit and clean and (not paired or before.get("command") == after.get("command")):
        found.append(
            "both measurements ran the same commit with no local changes: check that two versions were measured"
        )
    return found


def _gap(before: dict[str, Any], after: dict[str, Any]) -> str:
    try:
        seconds = abs(float(after["finished_epoch"]) - float(before["finished_epoch"]))
    except (KeyError, TypeError, ValueError):
        return "an unknown time"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def remeasured(*paths: Path) -> list[str]:
    """Other timing files beside ``paths`` that measured the same command: earlier attempts, perhaps."""
    found = []
    for path in paths:
        command = _command(path)
        others = sorted(
            other.name
            for other in path.parent.glob("*.json")
            if other.resolve() not in {p.resolve() for p in paths} and command and _command(other) == command
        )
        if others:
            found.append(f"{path.name}'s command was also measured in {', '.join(others)}: say why this one is used")
    return found


def _command(path: Path) -> Any:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record.get("command") if isinstance(record, dict) else None
