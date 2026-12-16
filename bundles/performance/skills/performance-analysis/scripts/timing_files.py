"""Timing files of the performance scripts: what one holds and how it is written and read (see ``measure.py``).

A timing file is JSON: the command, how it was timed, one entry per run, the rule for
calling a later version faster, and the machine and code it ran on. Files are created,
never replaced, so a measurement cannot be redone quietly after its result is known.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA = 1
MODES = ("wall", "reported")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_VERSIONS = "import importlib.metadata as m, json, sys; print(json.dumps({n: m.version(n) for n in sys.argv[1:]}))"


class TimingError(ValueError):
    """A measurement could not be taken, written or read."""


def target(directory: Path, name: str) -> Path:
    """The file for the measurement ``name`` in ``directory``, which must be free."""
    if not _NAME.fullmatch(name):
        raise TimingError(f"{name!r} is not a name: use letters, digits, '.', '_' and '-'")
    if directory.is_symlink():
        raise TimingError(f"{directory} is a symbolic link; the scripts do not write through links")

    path = directory / f"{name}.json"
    if path.exists() or path.is_symlink():
        raise TimingError(f"{path} exists; a measurement is never replaced, so give a new name")
    return path


def save(path: Path, record: dict[str, Any]) -> None:
    """Create ``path`` with ``record``; an existing file or link there is an error."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as handle:
            handle.write(json.dumps(record, indent=2, allow_nan=False) + "\n")
    except FileExistsError:
        raise TimingError(f"{path} appeared during the measurement; nothing was written") from None


def load(path: Path) -> dict[str, Any]:
    """Read a timing file and check that it holds what the comparison needs."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TimingError(f"{path} cannot be read as a timing file ({type(exc).__name__})") from None

    if not isinstance(record, dict) or record.get("schema") != SCHEMA or record.get("mode") not in MODES:
        raise TimingError(f"{path} is not a timing file of this version")
    runs = record.get("runs")
    if not isinstance(runs, list) or not all(_is_run(run) for run in runs):
        raise TimingError(f"{path}: every run needs a positive 'seconds'")
    if not _is_share(record.get("min_improvement")) or not isinstance(record.get("environment"), dict):
        raise TimingError(f"{path}: 'min_improvement' or 'environment' is missing or malformed")
    return record


def _is_run(run: Any) -> bool:
    seconds = run.get("seconds") if isinstance(run, dict) else None
    return isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 < seconds < float("inf")


def _is_share(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1


def environment(python: str, packages: list[str]) -> dict[str, Any]:
    """The machine and the code a measurement ran on, as far as the standard tools can tell."""
    return {
        "machine_id": hashlib.sha256(platform.node().encode()).hexdigest()[:12],  # not the host name itself
        "tmpdir_id": hashlib.sha256(os.environ.get("TMPDIR", "").encode()).hexdigest()[:12],
        "platform": platform.platform(),
        "cpu": _cpu(),
        "cpus": os.cpu_count(),
        "gpu": _lines(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]),
        "git": _git(),
        "packages": _packages(python, packages),
    }


def _cpu() -> str:
    if sys.platform == "darwin":
        return (_lines(["sysctl", "-n", "machdep.cpu.brand_string"]) or [platform.machine()])[0]
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return platform.processor() or platform.machine()
    names = [line.split(":", 1)[1].strip() for line in text.splitlines() if line.startswith("model name")]
    return names[0] if names else platform.machine()


def _git() -> dict[str, Any] | None:
    """The commit and whether the tree had uncommitted changes; None outside a git checkout."""
    commit = _lines(["git", "rev-parse", "HEAD"])
    if not commit:
        return None
    return {"commit": commit[0], "dirty": bool(_lines(["git", "status", "--porcelain"]))}


def _packages(python: str, packages: list[str]) -> dict[str, str]:
    """Versions of ``packages`` as the interpreter ``python`` sees them."""
    if not packages:
        return {}
    try:
        done = subprocess.run([python, "-c", _VERSIONS, *packages], capture_output=True, text=True, timeout=60)
        return dict(json.loads(done.stdout))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise TimingError(f"{python} could not report the versions of {', '.join(packages)}") from None


def _lines(command: list[str]) -> list[str]:
    """The output lines of a helper command, or nothing when it is missing or fails."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in done.stdout.splitlines() if line.strip()] if done.returncode == 0 else []
