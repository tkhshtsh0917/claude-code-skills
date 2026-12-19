#!/usr/bin/env python3
"""Copy bundles of skills, agents and rules into a project's .claude/ or into ~/.claude/.

Nothing is overwritten: a file that already exists, or would be written through a
link, is kept and reported. With ``--update``, the bundles' skills and agents are
made this version's (see update.py); rules are still kept. For a project, the bundles' entries missing from its
.gitignore are appended. Hosts the bundles reach and packages their scripts need
are printed, not configured. Nothing is written unless ``--write``.

Run it in your own terminal, not through Claude Code: a sandbox that protects
``.claude/skills`` (as claude-code-template's does) refuses these writes.

Usage:
    python3 tools/install.py --list
    python3 tools/install.py --project ../your-repo review ml            # show what would change
    python3 tools/install.py --project ../your-repo review ml --write    # apply it
    python3 tools/install.py --user knowledge --write                    # into ~/.claude
    python3 tools/install.py --project ../your-repo review --update --write    # to this version
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hooked  # noqa: E402
import install_files  # noqa: E402
import update  # noqa: E402
from bundles import Bundle, available  # noqa: E402
from ignores import append_ignores, linked, missing_ignores, not_ignored, tracked_anyway, unshared  # noqa: E402


def plan(chosen: list[Bundle], root: Path, into: Path) -> list[install_files.Copy]:
    """The copies of every chosen bundle's skills, agents and rules into ``root / into``."""
    return [copy for bundle in chosen for copy in install_files.plan(bundle.path, root, bundle.contents, into)]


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


def install_project(repository: Path, chosen: list[Bundle], write: bool, upgrade: bool = False) -> list[str]:
    """The notes of ``run_project``: what it does, keeps or warns about."""
    return run_project(repository, chosen, write, upgrade)[0]


def install_user(claude_dir: Path, chosen: list[Bundle], write: bool, upgrade: bool = False) -> list[str]:
    """The notes of ``run_user``."""
    return run_user(claude_dir, chosen, write, upgrade)[0]


def _writes(copies: list[install_files.Copy], extra: list[Path]) -> bool:
    """True if the plan adds, replaces or removes a file; kept files and warnings change nothing."""
    return bool(extra) or any(copy.action in ("add", "replace") for copy in copies)


def run_project(repository: Path, chosen: list[Bundle], write: bool, upgrade: bool = False) -> tuple[list[str], bool]:
    """Plan the bundles into ``repository/.claude``; apply the plan when ``write``.

    Returns the notes, and whether a file is written (or would be, without ``write``).
    """
    copies = plan(chosen, repository, Path(".claude"))
    extra: list[Path] = []
    notes: list[str] = []
    if upgrade:
        copies, extra, notes = update.plan(copies, repository / ".claude", chosen)
    copies, extra, held = hooked.hold_hooked(copies, extra, upgrade)
    if upgrade:
        refused = update.same_file(copies, extra) or update.git_problems(repository, update.touched(copies, extra))
        if refused:
            sys.exit(f"cannot update: {refused[0]}")
    ignores = missing_ignores(repository / ".gitignore", chosen)
    blocked = linked(repository / ".gitignore", repository)
    notes = install_files.describe(copies) + update.describe(copies, extra) + held + notes
    notes += [f"add to .gitignore: {line}" for line in ignores]
    if ignores and blocked:
        notes.append(f"skip {repository / '.gitignore'} (it is a link; add the lines by hand)")

    if write:
        notes += update.apply(copies, extra, repository / ".claude", backup=False) + install_files.apply(copies)
        if ignores and not blocked:
            append_ignores(repository / ".gitignore", ignores)
    notes += not_ignored(repository, chosen, [] if write and not blocked else ignores) + tracked_anyway(
        repository, chosen
    )
    notes += unshared(repository, [c.target for c in copies if c.action in ("add", "same", "replace")])
    return notes, _writes(copies, extra) or (bool(ignores) and not blocked)


def run_user(claude_dir: Path, chosen: list[Bundle], write: bool, upgrade: bool = False) -> tuple[list[str], bool]:
    """Plan the bundles into ``claude_dir`` (``~/.claude``, which may itself be a link); apply when ``write``.

    Returns the notes, and whether a file is written (or would be, without ``write``).
    """
    root = claude_dir.resolve()
    copies = plan(chosen, root, Path())
    extra: list[Path] = []
    notes: list[str] = []
    if upgrade:
        copies, extra, notes = update.plan(copies, root, chosen)
    copies, extra, held = hooked.hold_hooked(copies, extra, upgrade)
    clash = update.same_file(copies, extra) if upgrade else []
    if clash:
        sys.exit(f"cannot update: {clash[0]}")
    notes = install_files.describe(copies) + update.describe(copies, extra) + held + notes
    if write:
        notes += update.apply(copies, extra, root, backup=True) + install_files.apply(copies)
    return notes, _writes(copies, extra)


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
    parser.add_argument(
        "--update", action="store_true", help="replace the bundles' skills and agents with this version"
    )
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
        notes, changed = run_project(args.project.resolve(), chosen, args.write, args.update)
    else:
        notes, changed = run_user(user_dir(dict(os.environ)), chosen, args.write, args.update)

    print("\n".join(notes) if notes else "nothing to change")
    needs = requirements(chosen)
    if needs:
        print("\n" + "\n".join(needs))
    if changed and not args.write:
        print("\nrun again with --write to apply")
    elif notes and not changed:  # kept files and warnings only: nothing was written, and nothing would be
        print("\nnothing to change")


if __name__ == "__main__":
    main()
