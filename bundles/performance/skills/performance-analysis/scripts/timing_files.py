"""Timing files of the performance scripts: what one holds and how it is written and read (see ``measure.py``).

A timing file is JSON: the command, how it was timed, one entry per run, the rule for
calling a later version faster, and the machine and code it ran on. Files are created,
never replaced: measuring again needs a new name, and the comparison reports other files
in the folder that measured the same command.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SCHEMA = 1
MODES = ("wall", "reported")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class TimingError(ValueError):
    """A measurement could not be taken, written or read."""


def target(directory: Path, name: str) -> Path:
    """The file for the measurement ``name`` in ``directory``, which must be free."""
    if not _NAME.fullmatch(name):
        raise TimingError(f"{name!r} is not a name: use letters, digits, '.', '_' and '-'")
    refuse_links(directory)

    path = directory / f"{name}.json"
    if path.exists() or path.is_symlink():
        raise TimingError(f"{path} exists; a measurement is never replaced, so give a new name")
    return path


def refuse_links(path: Path, base: Path | None = None) -> None:
    """Refuse ``path`` if it or any folder above it, up to ``base`` (the working folder), is a symbolic link."""
    here = base or Path.cwd()
    current = path if path.is_absolute() else here / path
    while current != here and current != current.parent:
        if current.is_symlink():
            raise TimingError(f"{current} is a symbolic link; the scripts do not write through links")
        current = current.parent


def save(path: Path, record: dict[str, Any]) -> None:
    """Create ``path`` with ``record``; an existing file or link there is an error.

    The folders are checked for links once more, since the measured command ran after
    ``target`` looked. A change made between this check and the write is not caught.
    """
    try:
        refuse_links(path.parent)
    except TimingError as exc:
        raise TimingError(f"{exc}; it appeared during the measurement, and nothing was written") from None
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
    if not _names_machine(record["environment"]):
        # Two files that both lack these would otherwise pass as "the same machine".
        raise TimingError(f"{path}: 'environment' does not say which machine and GPUs it was measured on")
    return record


def _names_machine(environment: dict[str, Any]) -> bool:
    """True if a machine id is given, and the GPUs as a list (empty where there is none)."""
    identity = environment.get("machine_id")
    return isinstance(identity, str) and bool(identity.strip()) and isinstance(environment.get("gpu"), list)


def _is_run(run: Any) -> bool:
    seconds = run.get("seconds") if isinstance(run, dict) else None
    return isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 < seconds < float("inf")


def _is_share(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1
