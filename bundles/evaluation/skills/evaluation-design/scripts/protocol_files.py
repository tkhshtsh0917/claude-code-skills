"""Read an evaluation protocol and compare its files with the lock (see ``protocol.py``)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

TESTS = ("randomization", "t")
_LOCKED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)


class ProtocolError(ValueError):
    """The protocol files are missing or do not say what the scripts need."""


@dataclass
class LockState:
    """How the files of a suite compare with its lock."""

    locked_at: str = ""
    revisions: int = 0
    changed: list[str] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)

    @property
    def intact(self) -> bool:
        return bool(self.locked_at) and not self.changed


def replace_file(path: Path, text: str) -> None:
    """Write ``path`` as a new file and rename it into place, so a link there is replaced, never written through."""
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def refuse_inside_claude_code(action: str) -> None:
    """Stop when Claude Code started this process: locking and confirming are the user's own steps.

    Claude Code sets ``CLAUDECODE`` in the processes it starts. This catches a slip, not a
    process that removes the variable.
    """
    if os.environ.get("CLAUDECODE"):
        raise ProtocolError(f"{action} is for your own terminal, outside Claude Code (CLAUDECODE is set here)")


def load_protocol(suite: Path) -> dict[str, Any]:
    """Read and validate ``protocol.json``; ``protocol.md`` must exist and say something."""
    try:
        protocol = json.loads((suite / "protocol.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProtocolError(f"cannot read {suite / 'protocol.json'}: {exc}") from exc
    if not (suite / "protocol.md").is_file() or not (suite / "protocol.md").read_text(encoding="utf-8").strip():
        raise ProtocolError(f"{suite / 'protocol.md'} is missing or empty: write down what is measured and why")

    problems = _problems(protocol) or _not_held_out(suite, protocol)
    if problems:
        raise ProtocolError("protocol.json: " + "; ".join(problems))
    return protocol


def _not_held_out(suite: Path, protocol: dict[str, Any]) -> list[str]:
    """Why the confirm qrels are not held out: the dev split or ``frozen`` names the same file.

    Development runs read the dev qrels and the frozen files, so the confirm qrels must be
    neither, however the paths are spelled (links, ``..``, letter case where that is ignored).
    Checked whenever the protocol is read, locked or not. The confirm file itself may be
    missing or unreadable here, as it is in a session that must not see it.
    """
    if not protocol.get("confirm"):
        return []
    confirm = resolve(suite, protocol["confirm"]["qrels"])
    problems = []
    if _same_file(resolve(suite, protocol["dev"]["qrels"]), confirm):
        problems.append("the dev and confirm qrels are the same file: the confirm split must be held out")
    listed = [path for path in protocol.get("frozen", []) if _same_file(resolve(suite, path), confirm)]
    if listed:
        problems.append(f"'frozen' lists the confirm qrels ({listed[0]}): development runs read frozen files")
    return problems


def _same_file(one: Path, other: Path) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:  # one of them is missing or cannot be read: compare the paths
        return os.path.realpath(one) == os.path.realpath(other)


def _problems(protocol: Any) -> list[str]:
    """What is wrong with the content of ``protocol.json``."""
    if not isinstance(protocol, dict):
        return ["must be a JSON object"]
    measures = protocol.get("measures")
    problems = []

    if not isinstance(measures, list) or not all(isinstance(m, str) and m for m in measures):
        problems.append("'measures' must be a list of measure names")
    elif protocol.get("primary") not in measures:
        problems.append("'primary' must be one of 'measures'")
    if not isinstance(protocol.get("baseline"), str) or not protocol["baseline"]:
        problems.append("'baseline' must name the run to compare with")
    if not _number(protocol.get("alpha")) or not 0 < protocol["alpha"] < 1:
        problems.append("'alpha' must be between 0 and 1")
    if not _number(protocol.get("min_effect")) or protocol["min_effect"] < 0:
        problems.append("'min_effect' must be a number, zero or more")
    if protocol.get("test") not in TESTS:
        problems.append(f"'test' must be one of {', '.join(TESTS)}")

    for split in ("dev", "confirm"):
        section = protocol.get(split)
        if split == "confirm" and section is None:
            continue
        if not isinstance(section, dict) or not isinstance(section.get("qrels"), str) or not section["qrels"]:
            problems.append(f"'{split}' must have a 'qrels' path")
    if not isinstance(protocol.get("frozen", []), list) or not all(
        isinstance(f, str) for f in protocol.get("frozen", [])
    ):
        problems.append("'frozen' must be a list of paths")
    return problems


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def resolve(suite: Path, path: str) -> Path:
    """A path from the protocol: ``~`` is the home folder, a relative path starts at the suite."""
    expanded = Path(path).expanduser()
    return expanded if expanded.is_absolute() else suite / expanded


def tracked(suite: Path, protocol: dict[str, Any]) -> dict[str, Path]:
    """The files a lock covers, by label. The confirm qrels carry a ``confirm:`` label."""
    files = {name: suite / name for name in ("protocol.json", "protocol.md")}
    files[protocol["dev"]["qrels"]] = resolve(suite, protocol["dev"]["qrels"])
    for path in protocol.get("frozen", []):
        files[path] = resolve(suite, path)
    if protocol.get("confirm"):
        files["confirm:" + protocol["confirm"]["qrels"]] = resolve(suite, protocol["confirm"]["qrels"])
    return files


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock_state(suite: Path, protocol: dict[str, Any], *, confirm: bool) -> LockState:
    """Compare the suite with ``protocol.lock``. Confirm files are read only when ``confirm`` is set."""
    try:
        lock = json.loads((suite / "protocol.lock").read_text(encoding="utf-8"))
        recorded, state = dict(lock["files"]), _lock_header(lock)
    except (OSError, ValueError, KeyError, TypeError):
        return LockState()  # a lock that cannot be read counts as none, so nothing trusts it

    files = tracked(suite, protocol)
    state.changed = sorted(set(recorded) ^ set(files))
    for label, path in files.items():
        if label not in recorded:
            continue
        if label.startswith("confirm:") and not confirm:
            state.unchecked.append(label)
            continue
        try:
            if digest(path) != recorded[label]:
                state.changed.append(label)
        except OSError:
            state.changed.append(f"{label} (cannot be read)")
    return state


def _lock_header(lock: dict[str, Any]) -> LockState:
    """The date and revision count of a lock; ValueError unless they are what ``protocol.py lock`` writes.

    The date must be a UTC time that exists, written as ``2026-01-31T12:00:00Z``.
    """
    locked_at, revisions = lock["locked_at"], lock.get("revisions", 0)
    if not isinstance(locked_at, str) or not _LOCKED_AT.fullmatch(locked_at):
        raise ValueError("locked_at is not a UTC time such as 2026-01-31T12:00:00Z")
    datetime.strptime(locked_at, "%Y-%m-%dT%H:%M:%SZ")  # ValueError for a day or time that does not exist
    if not isinstance(revisions, int) or isinstance(revisions, bool) or revisions < 0:
        raise ValueError("revisions is not a count")
    return LockState(locked_at, revisions)
