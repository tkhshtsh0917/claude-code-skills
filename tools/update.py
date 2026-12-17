"""Bring installed bundles in line with this version (install.py --update).

A bundle's skills and agents belong to the bundle: an old copy keeps the bugs later
versions fixed. So an update replaces the skill and agent files whose content or
permissions differ, adds the missing ones and removes files in a bundle's skill folders
that the bundle no longer ships. A skill or agent of yours with the same name as a
bundle's is treated as the bundle's. Nothing is written or removed through a link. Rules are left alone, since a project trims them: those that differ are listed
to compare by hand. Skills and agents a bundle dropped (its ``retired`` list) are
reported, not removed.

In a project the update needs every file it changes to be tracked by git and
unchanged, so ``git diff`` shows every change and can undo it. ``~/.claude`` is usually
no git checkout, so there every file replaced or removed is first copied to a new
backup folder beside it (beside the real folder, if ``~/.claude`` is a link).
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
    marked = [_replace(c) if _stale(c, claude_dir) else c for c in copies]
    shipped = {c.target for c in copies}
    extra = []
    for folder in _skill_folders(claude_dir, chosen):
        if install_files.through_link(claude_dir, folder.relative_to(claude_dir)) or not folder.is_dir():
            continue  # nothing is written or removed through a link, as when installing
        present = folder.rglob("*")
        extra += sorted(p for p in present if (p.is_file() or p.is_symlink()) and p not in shipped
                        and not install_files.skipped(p))  # fmt: skip
    retired = [
        f"{claude_dir / entry} was dropped from the {b.name} bundle; remove it unless you still want it"
        for b in chosen for entry in b.retired if (claude_dir / entry).exists()
    ]  # fmt: skip
    return marked, extra, retired


def touched(copies: list[install_files.Copy], extra: list[Path]) -> list[Path]:
    return [c.target for c in copies if c.action == "replace"] + extra


def git_problems(repository: Path, paths: list[Path]) -> list[str]:
    """Reasons an update in ``repository`` cannot be reviewed and undone with git; empty when it can.

    Every file it would change must be tracked (not ignored, not new) and unchanged.
    """
    if not paths:
        return []
    names = [str(path.relative_to(repository)) for path in paths]
    try:
        status = _git(repository, "status", "--porcelain", "--", *names)
        entries = [e for e in _git(repository, "ls-files", "-v", "-z", "--", *names).stdout.split("\0") if e]
    except OSError:
        return ["git is not available; --update in a project needs it, so the changes can be reviewed and undone"]
    if status.returncode != 0:
        return [f"{repository} is not a git checkout; --update in a project needs one"]
    if status.stdout.strip():
        first = status.stdout.strip().splitlines()[0][3:]
        return [f"{first} has uncommitted or untracked changes; commit or discard them first"]
    hidden = [entry[2:] for entry in entries if entry[:1].islower() or entry[:1] == "S"]
    if hidden:  # assume-unchanged (lower-case tag) or skip-worktree (S): git hides their local edits
        return [f"{hidden[0]} is marked assume-unchanged or skip-worktree, so git cannot show its local edits"]
    tracked = {entry[2:] for entry in entries}
    untracked = [name for name in names if name not in tracked]
    if untracked:
        return [f"{untracked[0]} is not tracked by git (ignored or never committed), so the change could not be undone"]
    return []


def same_file(copies: list[install_files.Copy], extra: list[Path]) -> list[str]:
    """Extra files that are another name for an installed one (on a file system that ignores case, say).

    Removing such a file would remove the installed one with it.
    """
    targets = [c.target for c in copies if c.target.exists()]
    return [
        f"{path} and {target} are the same file here (as on a file system that ignores case); rename it by hand"
        for path in extra
        for target in targets
        if path.exists() and os.path.samefile(path, target)
    ][:1]


def _git(repository: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repository), *args], capture_output=True, text=True)


def describe(copies: list[install_files.Copy], extra: list[Path]) -> list[str]:
    return [f"replace {c.target}" for c in copies if c.action == "replace"] + [f"remove {path}" for path in extra]


def apply(copies: list[install_files.Copy], extra: list[Path], claude_dir: Path, backup: bool) -> list[str]:
    """Replace the marked files and remove the extra ones, never through a link; back them up first if asked."""
    saved = _back_up(claude_dir, touched(copies, extra)) if backup else None  # before anything changes
    for copy in copies:
        if copy.action != "replace":
            continue
        if install_files.through_link(copy.root, copy.target.relative_to(copy.root)):
            raise RuntimeError(f"{copy.target} became a link; stopped before writing it")
        fd, tmp = tempfile.mkstemp(dir=str(copy.target.parent), prefix=".update-")
        with os.fdopen(fd, "wb") as handle:
            handle.write(copy.source.read_bytes())
        os.chmod(tmp, _mode(copy))
        os.replace(tmp, copy.target)  # replaces the name itself, never a file a link points to
    for path in extra:
        if install_files.through_link(claude_dir, path.parent.relative_to(claude_dir)):
            raise RuntimeError(f"{path.parent} became a link; stopped before removing {path.name}")
        path.unlink()
    return [f"backup: {saved}"] if saved else []


def _back_up(claude_dir: Path, paths: list[Path]) -> Path | None:
    """Copy ``paths`` into a new folder beside ``claude_dir``, keeping their places under it."""
    if not paths:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = Path(tempfile.mkdtemp(prefix=f"{claude_dir.name}.bundles-backup-{stamp}-", dir=str(claude_dir.parent)))
    for path in paths:
        target = folder / path.relative_to(claude_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target, follow_symlinks=False)  # a link is kept as a link, not as what it points to
    return folder


def _skill_folders(claude_dir: Path, chosen: list[Bundle]) -> list[Path]:
    return [
        claude_dir / "skills" / s.name
        for b in chosen
        if (b.path / "skills").is_dir()
        for s in sorted((b.path / "skills").iterdir())
        if s.is_dir()
    ]


def _stale(copy: install_files.Copy, claude_dir: Path) -> bool:
    """A skill or agent file whose content or permissions differ from the bundle's."""
    if copy.target.relative_to(claude_dir).parts[0] not in OWNED or not copy.target.is_file():
        return False
    differs = copy.action == "conflict"
    return differs or (copy.action == "same" and _mode(copy) != copy.target.stat().st_mode & 0o777)


def _mode(copy: install_files.Copy) -> int:
    """The bundle's execute bits on the installed file's read and write bits, which are never widened."""
    current = copy.target.stat().st_mode & 0o666 if copy.target.exists() else 0o644
    return current | (copy.source.stat().st_mode & 0o111 & (current & 0o444) >> 2)  # execute only where readable


def _replace(copy: install_files.Copy) -> install_files.Copy:
    return install_files.Copy(copy.source, copy.target, "replace", copy.root)
