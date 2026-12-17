#!/usr/bin/env python3
"""Set up Lean 4 and Mathlib for /equivalence-proof: one read-only Mathlib per revision, shared by projects.

    lean_store.py create            in your own terminal: download a Mathlib into a new store
    lean_store.py init [DIR]        make DIR (default proofs) a Lean project on the newest store
    lean_store.py link [DIR]        point DIR/.lake/packages at the store its manifest pins

A store is ``~/.cache/claude-proof/mathlib-<revision>`` (``$CLAUDE_PROOF_STORE`` moves
the folder). ``create`` needs the network and writes outside the project, so it refuses
to run inside Claude Code; it uses Mathlib's current release and its Lean version, and
leaves the store read-only, so that a stray ``lake clean`` or ``lake update`` in a
project cannot change the Mathlib that proofs depend on. ``init`` and ``link`` only
write inside the project. A project commits its ``lean-toolchain``, ``lakefile.toml``
and ``lake-manifest.json``; ``.lake/`` stays out of git.

Run with ``python3 -I`` (Python 3.9+, standard library only; macOS and Linux). Needs elan.
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves the script's folder out

from lean_tools import ProofError, find_lake, mathlib_revision, refuse_inside_claude_code, store_for, store_root  # noqa: E402

PROJECT_FILES = ("lean-toolchain", "lakefile.toml", "lake-manifest.json", ".gitignore")


def create() -> Path:
    """Download the current Mathlib into a new store, check that it builds, and make it read-only."""
    refuse_inside_claude_code("creating a store")
    lake, root = find_lake(), store_root()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="new-", dir=root))
    project = work / "proofs"

    _run([lake, "+leanprover-community/mathlib4:lean-toolchain", "new", "proofs", "math"], work)
    _run([lake, "exe", "cache", "get"], project)
    _run([lake, "build"], project)

    store = store_for(mathlib_revision(project))
    if store.exists():
        shutil.rmtree(work)
        print(f"{store} already holds this Mathlib; nothing was changed")
        return store
    project.rename(store)
    work.rmdir()
    _read_only(store)
    print(f"created {store} (read-only)")
    return store


def init(target: Path) -> None:
    """Make ``target`` a Lean project on the newest store, then link it."""
    if target.exists() and any(target.iterdir()):
        raise ProofError(f"{target} exists and is not empty; use 'link' for an existing proofs project")
    stores = sorted(store_root().glob("mathlib-*"), key=_modified)
    if not stores:
        raise ProofError("no store yet: run 'lean_store.py create' in your own terminal first")

    target.mkdir(parents=True, exist_ok=True)
    for name in PROJECT_FILES:
        if (stores[-1] / name).is_file():
            shutil.copyfile(stores[-1] / name, target / name)
    link(target)


def link(target: Path) -> None:
    """Point ``target/.lake/packages`` at the store that its manifest and toolchain match."""
    store = store_for(mathlib_revision(target))
    if not store.is_dir():
        raise ProofError(f"{store} does not exist: run 'lean_store.py create' in your own terminal")
    if (store / "lean-toolchain").read_text().strip() != (target / "lean-toolchain").read_text().strip():
        raise ProofError(f"{target / 'lean-toolchain'} does not match the store's Lean version")

    packages = target / ".lake" / "packages"
    wanted = store / ".lake" / "packages"
    if packages.is_symlink() and Path(os.readlink(packages)) == wanted:
        print(f"{packages} already points at {wanted}")
        return
    if packages.exists() or packages.is_symlink():
        raise ProofError(f"{packages} exists; move it aside, then link again")
    packages.parent.mkdir(parents=True, exist_ok=True)
    packages.symlink_to(wanted, target_is_directory=True)
    print(f"linked {packages} -> {wanted}")


def _modified(path: Path) -> float:
    return path.stat().st_mtime


def _run(command: list[str], folder: Path) -> None:
    print("$", " ".join(command), flush=True)
    if subprocess.run(command, cwd=folder).returncode != 0:
        raise ProofError(f"'{' '.join(command)}' failed in {folder}; the partial download is left there")


def _read_only(folder: Path) -> None:
    """Remove every write bit under ``folder``, links left alone; ``chmod -R u+w`` undoes it before deleting."""
    for path in [folder, *folder.rglob("*")]:
        if not path.is_symlink():
            path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("create", help="download a Mathlib into a new read-only store (your terminal)")
    for name in ("init", "link"):
        action = actions.add_parser(name)
        action.add_argument("dir", nargs="?", type=Path, default=Path("proofs"))
    args = parser.parse_args()

    try:
        if args.action == "create":
            create()
        else:
            (init if args.action == "init" else link)(args.dir)
    except ProofError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
