"""Bring installed bundles in line with this version (install.py --update).

A bundle's skills and agents belong to the bundle: an old copy keeps the bugs later
versions fixed. So an update replaces the skill and agent files that differ, adds the
missing ones and removes files in a bundle's skill folders that the bundle no longer
ships. Rules are left alone, since a project trims them: those that differ are listed
to compare by hand. Skills and agents a bundle dropped (its ``retired`` list) are
reported, not removed.

In a project the update needs a git checkout with no uncommitted changes in the files
it touches, so ``git diff`` shows every change. ``~/.claude`` is usually no git
checkout, so there every file replaced or removed is first copied to a backup folder
beside it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import install_files
from bundles import Bundle

OWNED = ("skills", "agents")


def plan(
    copies: list[install_files.Copy], claude_dir: Path, chosen: list[Bundle]
) -> tuple[list[install_files.Copy], list[Path], list[str]]:
    """Mark the skill and agent files that differ for replacement; list extra files and retired entries."""
    marked = [_replace(c) if c.action == "conflict" and _owned(c.target, claude_dir) else c for c in copies]
    shipped = {c.target for c in copies}
    extra = []
    for folder in _skill_folders(claude_dir, chosen):
        present = folder.rglob("*") if folder.is_dir() and not folder.is_symlink() else []
        extra += sorted(p for p in present if p.is_file() and p not in shipped and not install_files.skipped(p))
    retired = [
        f"{claude_dir / entry} was dropped from the {b.name} bundle; remove it unless you still want it"
        for b in chosen for entry in b.retired if (claude_dir / entry).exists()
    ]  # fmt: skip
    return marked, extra, retired


def touched(copies: list[install_files.Copy], extra: list[Path]) -> list[Path]:
    return [c.target for c in copies if c.action == "replace"] + extra


def git_problems(repository: Path, paths: list[Path]) -> list[str]:
    """Reasons an update in ``repository`` cannot be reviewed and undone with git; empty when it can."""
    if not paths:
        return []
    command = ["git", "-C", str(repository), "status", "--porcelain", "--", *map(str, paths)]
    try:
        status = subprocess.run(command, capture_output=True, text=True)
    except OSError:
        return ["git is not available; --update in a project needs it, so the changes can be reviewed and undone"]
    if status.returncode != 0:
        return [f"{repository} is not a git checkout; --update in a project needs one"]
    if status.stdout.strip():
        first = status.stdout.strip().splitlines()[0][3:]
        return [f"{first} has uncommitted or untracked changes; commit or discard them first"]
    return []


def describe(copies: list[install_files.Copy], extra: list[Path]) -> list[str]:
    return [f"replace {c.target}" for c in copies if c.action == "replace"] + [f"remove {path}" for path in extra]


def apply(copies: list[install_files.Copy], extra: list[Path], claude_dir: Path, backup: bool) -> list[str]:
    """Replace the marked files and remove the extra ones, never through a link; back them up first if asked."""
    saved = _back_up(claude_dir, touched(copies, extra)) if backup else None
    for copy in copies:
        if copy.action != "replace":
            continue
        if install_files.through_link(copy.root, copy.target.relative_to(copy.root)):
            raise RuntimeError(f"{copy.target} became a link; stopped before writing it")
        fd, tmp = tempfile.mkstemp(dir=str(copy.target.parent), prefix=".update-")
        with os.fdopen(fd, "wb") as handle:
            handle.write(copy.source.read_bytes())
        os.chmod(tmp, copy.source.stat().st_mode & 0o777)
        os.replace(tmp, copy.target)  # replaces the name itself, never a file a link points to
    for path in extra:
        path.unlink()
    return [f"backup: {saved}"] if saved else []


def _back_up(claude_dir: Path, paths: list[Path]) -> Path | None:
    """Copy ``paths`` into a new folder beside ``claude_dir``, keeping their places under it."""
    if not paths:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = claude_dir.with_name(f"{claude_dir.name}.bundles-backup-{stamp}")
    folder.mkdir()  # fails if it exists: never mixes two backups
    for path in paths:
        target = folder / path.relative_to(claude_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return folder


def _skill_folders(claude_dir: Path, chosen: list[Bundle]) -> list[Path]:
    return [
        claude_dir / "skills" / s.name
        for b in chosen
        if (b.path / "skills").is_dir()
        for s in sorted((b.path / "skills").iterdir())
        if s.is_dir()
    ]


def _owned(target: Path, claude_dir: Path) -> bool:
    return target.relative_to(claude_dir).parts[0] in OWNED


def _replace(copy: install_files.Copy) -> install_files.Copy:
    return install_files.Copy(copy.source, copy.target, "replace", copy.root)
