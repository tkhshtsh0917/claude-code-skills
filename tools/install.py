#!/usr/bin/env python3
"""Copy bundles of skills, agents and rules into a project's .claude/ or into ~/.claude/.

Nothing is overwritten: a file that already exists, or would be written through a
link, is kept and reported. For a project, the bundles' entries missing from its
.gitignore are appended. Hosts the bundles reach and packages their scripts need
are printed, not configured. Nothing is written unless ``--write``.

Run it in your own terminal, not through Claude Code: a sandbox that protects
``.claude/skills`` (as claude-code-template's does) refuses these writes.

Usage:
    python3 tools/install.py --list
    python3 tools/install.py --project ../your-repo review ml            # show what would change
    python3 tools/install.py --project ../your-repo review ml --write    # apply it
    python3 tools/install.py --user knowledge --write                    # into ~/.claude
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_files  # noqa: E402
from bundles import Bundle, available  # noqa: E402

GITIGNORE_HEADER = "# Claude Code bundles (from claude-code-skills)"


def plan(chosen: list[Bundle], root: Path, into: Path) -> list[install_files.Copy]:
    """The copies of every chosen bundle's skills, agents and rules into ``root / into``."""
    return [copy for bundle in chosen for copy in install_files.plan(bundle.path, root, bundle.contents, into)]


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


def requirements(chosen: list[Bundle]) -> list[str]:
    """What the bundles need that the installer does not set up: network hosts and Python packages."""
    notes = []
    for bundle in chosen:
        if bundle.hosts:
            hosts = ", ".join(bundle.hosts)
            notes.append(f"{bundle.name} reaches {hosts}; under a sandbox allowlist, allow them (see README)")
        if bundle.python:
            notes.append(f"{bundle.name} needs {', '.join(bundle.python)}: uv add --dev {' '.join(bundle.python)}")
    return notes


def install_project(repository: Path, chosen: list[Bundle], write: bool) -> list[str]:
    """Plan the bundles into ``repository/.claude``; apply the plan when ``write``."""
    copies = plan(chosen, repository, Path(".claude"))
    ignores = missing_ignores(repository / ".gitignore", chosen)
    linked = _linked(repository / ".gitignore", repository)
    notes = install_files.describe(copies) + [f"add to .gitignore: {line}" for line in ignores]
    if ignores and linked:
        notes.append(f"skip {repository / '.gitignore'} (it is a link; add the lines by hand)")

    if write:
        notes += install_files.apply(copies)
        if ignores and not linked:
            append_ignores(repository / ".gitignore", ignores)
    return notes


def _linked(path: Path, root: Path) -> bool:
    """True if writing ``path`` would reach another file: a symbolic link on the way, or a hard link."""
    symbolic = install_files.through_link(root, path.relative_to(root))
    return symbolic or (path.is_file() and path.stat().st_nlink > 1)


def install_user(claude_dir: Path, chosen: list[Bundle], write: bool) -> list[str]:
    """Plan the bundles into ``claude_dir`` (``~/.claude``, which may itself be a link); apply when ``write``."""
    copies = plan(chosen, claude_dir.resolve(), Path())
    notes = install_files.describe(copies)
    if write:
        notes += install_files.apply(copies)
    return notes


def user_dir(environ: dict[str, str]) -> Path:
    """Where Claude Code keeps user skills, agents and rules: ``CLAUDE_CONFIG_DIR`` or ``~/.claude``."""
    configured = environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".claude"


def choose(names: list[str], scope: str, bundles: dict[str, Bundle]) -> list[Bundle]:
    """The named bundles; exit with a reason for an unknown name or a scope a bundle does not allow."""
    unknown = [name for name in names if name not in bundles]
    if unknown:
        sys.exit(f"unknown bundle: {', '.join(unknown)} (see --list)")

    refused = [name for name in names if scope not in bundles[name].scopes]
    if refused:
        sys.exit(f"not for the {scope} scope: {', '.join(refused)} (see --list)")
    return [bundles[name] for name in dict.fromkeys(names)]


def listing(bundles: dict[str, Bundle]) -> str:
    """One line per bundle: name, where it may go, and what it is for."""
    lines = [f"{b.name:<12} {'/'.join(b.scopes):<13} {b.description}" for b in bundles.values()]
    return "\n".join(lines) or "no bundles"


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--project", type=Path, help="repository to install into (its .claude/ folder)")
    where.add_argument("--user", action="store_true", help="install into ~/.claude for every project")
    where.add_argument("--list", action="store_true", help="list the bundles")
    parser.add_argument("bundles", nargs="*", help="bundle names")
    parser.add_argument("--write", action="store_true", help="apply the changes instead of only showing them")
    args = parser.parse_args(argv)

    if not args.list and not args.bundles:
        parser.error("name at least one bundle (see --list)")
    if args.project and not args.project.is_dir():
        parser.error(f"{args.project} is not an existing directory")
    return args


def main() -> None:
    args = parse()
    try:
        bundles = available()
    except ValueError as exc:
        sys.exit(f"broken bundle:\n{exc}")
    if args.list:
        print(listing(bundles))
        return

    chosen = choose(args.bundles, "project" if args.project else "user", bundles)
    if args.project:
        notes = install_project(args.project.resolve(), chosen, args.write)
    else:
        notes = install_user(user_dir(dict(os.environ)), chosen, args.write)

    print("\n".join(notes) if notes else "nothing to change")
    needs = requirements(chosen)
    if needs:
        print("\n" + "\n".join(needs))
    if notes and not args.write:
        print("\nrun again with --write to apply")


if __name__ == "__main__":
    main()
