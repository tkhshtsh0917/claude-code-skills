"""Copy files into place without overwriting anything.

A file is added when the destination lacks it, skipped when the destination
already has the same content, and reported as a conflict when it differs; the
existing file is always kept. Used by install.py. claude-code-template has the
same module as .template/install_files.py.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

_SKIP = {"__pycache__", ".mypy_cache", ".ruff_cache", ".DS_Store"}


@dataclass(frozen=True)
class Copy:
    """One file to copy, and what would happen to it."""

    source: Path
    target: Path
    action: str  # "add", "same", "conflict", "link" (a link at the target), "source link" or "replace"
    root: Path = Path("/")  # the target root, from which links are looked for again when copying


def plan(source_root: Path, target_root: Path, names: Iterable[str], into: Path = Path()) -> list[Copy]:
    """List the copies for the named files and folders under ``source_root``.

    Each file goes to the same relative path under ``target_root / into``. Links are
    looked for from ``target_root`` down, so a linked ``into`` folder counts too.
    """
    copies = []
    for name in names:
        base = source_root / name
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file())
        for source in files:
            relative = into / source.relative_to(source_root)
            if skipped(relative):
                continue
            target = target_root / relative
            if through_link(source_root, source.relative_to(source_root)):
                action = "source link"  # copying would take along whatever the link points to
            elif through_link(target_root, relative):
                action = "link"  # writing would follow the link out of the target folder
            elif not target.exists():
                action = "add"
            elif target.is_file() and source.read_bytes() == target.read_bytes():  # filecmp caches by size and mtime
                action = "same"
            else:
                action = "conflict"
            copies.append(Copy(source, target, action, target_root))
    return copies


def skipped(path: Path) -> bool:
    """True for caches and other files that are never copied (``__pycache__``, ``.DS_Store``)."""
    return bool(_SKIP & set(path.parts))


def through_link(root: Path, relative: Path) -> bool:
    """True if the target or a folder between ``root`` and it is a symbolic link."""
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            return True
    return False


def describe(copies: list[Copy]) -> list[str]:
    """One line per file that would be added or is kept as it is."""
    lines = [f"add {c.target}" for c in copies if c.action == "add"]
    lines += [f"keep {c.target} (differs from the bundle; compare by hand)" for c in copies if c.action == "conflict"]
    lines += [f"skip {c.target} (a symbolic link is in the way; copy it by hand)" for c in copies if c.action == "link"]
    lines += [f"skip {c.target} (the bundle's file is a symbolic link)" for c in copies if c.action == "source link"]
    return lines


def apply(copies: list[Copy]) -> list[str]:
    """Copy the files marked ``add``, keeping their permission bits; report files that appeared since the plan.

    Each file is created exclusively, so a file or link that appeared at its name after
    ``plan`` is kept, and the folders on its way are checked for links again.
    """
    skipped = []
    for copy in copies:
        if copy.action != "add":
            continue
        copy.target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if through_link(copy.root, copy.target.relative_to(copy.root)):
                raise FileExistsError("a folder on the way became a link")
            with copy.target.open("xb") as handle:
                handle.write(copy.source.read_bytes())
        except FileExistsError:
            skipped.append(f"skip {copy.target} (it appeared or changed while installing; compare by hand)")
            continue
        shutil.copymode(copy.source, copy.target)
    return skipped
