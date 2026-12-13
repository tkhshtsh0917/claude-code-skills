"""The .gitignore lines a project needs for its bundles: which are missing, and appending them."""

from __future__ import annotations

from pathlib import Path

import install_files
from bundles import Bundle

GITIGNORE_HEADER = "# Claude Code bundles (from claude-code-skills)"


def missing_ignores(path: Path, chosen: list[Bundle]) -> list[str]:
    """The chosen bundles' .gitignore entries that ``path`` lacks, each once."""
    present = {line.strip() for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
    wanted = dict.fromkeys(line for bundle in chosen for line in bundle.gitignore)
    return [line for line in wanted if line not in present]


def append_ignores(path: Path, lines: list[str]) -> None:
    """Append ``lines`` to a .gitignore under a comment, keeping its bytes and line endings."""
    old = path.read_bytes() if path.exists() else b""
    end = b"\r\n" if b"\r\n" in old else b"\n"
    block = [b"", GITIGNORE_HEADER.encode(), *(line.encode() for line in lines), b""]

    with path.open("ab") as handle:  # append in place: no rewrite of what is there
        handle.write((end if old and not old.endswith(b"\n") else b"") + end.join(block))


def linked(path: Path, root: Path) -> bool:
    """True if writing ``path`` would reach another file: a symbolic link on the way, or a hard link."""
    symbolic = install_files.through_link(root, path.relative_to(root))
    return symbolic or (path.is_file() and path.stat().st_nlink > 1)
