"""The .gitignore lines a project needs for its bundles: which are missing, and appending them."""

from __future__ import annotations

import fnmatch
import subprocess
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


def not_ignored(repository: Path, chosen: list[Bundle], pending: list[str]) -> list[str]:
    """Warn about the bundles' entries that git would still track, asking git (a later ``!`` line wins).

    ``pending`` are entries not written yet and are left out. Outside a git checkout nothing is checked.
    """
    samples = {line: _sample(line) for bundle in chosen for line in bundle.gitignore if line not in pending}
    if not samples:
        return []
    try:
        found = subprocess.run(
            ["git", "-C", str(repository), "check-ignore", "--no-index", "--stdin", "-z"],
            input="\0".join(samples.values()) + "\0", capture_output=True, text=True,
        )  # fmt: skip
    except OSError:
        return []
    if found.returncode not in (0, 1):
        return []
    ignored = set(found.stdout.split("\0"))
    return [f"warning: git does not ignore {line} here (a later '!' line, perhaps); it could be committed"
            for line, sample in samples.items() if sample not in ignored]  # fmt: skip


def _sample(line: str) -> str:
    """A path the entry should match: a file in a folder entry, a name for a ``*`` pattern."""
    entry = line.lstrip("/").replace("*", "sample")
    return entry + ("sample" if entry.endswith("/") else "")


def unshared(repository: Path, installed: list[Path]) -> list[str]:
    """Warn when git ignores installed files: a clone would get the skills without them (or a hook without its script).

    Files git already tracks are left out, since ignoring does not stop their commits.
    """
    names = [str(path.relative_to(repository)) for path in installed]
    ignored = sorted(_ask_git(repository, ["check-ignore", "--stdin", "-z"], names))
    if not ignored:
        return []
    more = f" and {len(ignored) - 1} more" if len(ignored) > 1 else ""
    return [f"warning: git ignores {ignored[0]}{more}, so a clone would lack them; change the .gitignore"
            " or add them with 'git add -f'"]  # fmt: skip


def tracked_anyway(repository: Path, chosen: list[Bundle]) -> list[str]:
    """Warn about files git tracks although a bundle's entry ignores them: ignoring does not stop their commits."""
    tracked = _ask_git(repository, ["ls-files", "-z", "--cached", "--ignored", "--exclude-standard"], [])
    entries = [line.lstrip("/") for bundle in chosen for line in bundle.gitignore]
    ours = sorted(name for name in tracked if any(_covers(entry, name) for entry in entries))
    return [f"warning: git tracks {name} although it should be ignored; 'git rm --cached {name}' stops that"
            for name in ours]  # fmt: skip


def _covers(entry: str, name: str) -> bool:
    if entry.endswith("/"):
        return f"/{entry}" in f"/{name}"
    return fnmatch.fnmatchcase(name, entry) or fnmatch.fnmatchcase(name.rsplit("/", 1)[-1], entry)


def _ask_git(repository: Path, args: list[str], paths: list[str]) -> set[str]:
    """The NUL-separated names git prints; empty outside a git checkout or without git."""
    if args[0] == "check-ignore" and not paths:
        return set()
    try:
        done = subprocess.run(
            ["git", "-C", str(repository), *args], input="\0".join(paths) + "\0" if paths else None,
            capture_output=True, text=True,
        )  # fmt: skip
    except OSError:
        return set()
    return {name for name in done.stdout.split("\0") if name} if done.returncode in (0, 1) else set()
