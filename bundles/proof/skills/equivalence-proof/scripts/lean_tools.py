"""Finding Lean's tools and the shared Mathlib stores (see ``lean_store.py``)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path


class ProofError(RuntimeError):
    """A step of the proof workflow could not be done; the message says why."""


def find_lake() -> str:
    """``lake`` on the PATH, else the one elan installs in ``~/.elan/bin``."""
    found = shutil.which("lake") or str(Path.home() / ".elan" / "bin" / "lake")
    if not Path(found).is_file():
        raise ProofError("lake was not found: install elan (https://lean-lang.org) and open a new terminal")
    return found


def store_root() -> Path:
    """The folder holding one read-only Mathlib per revision: ``$CLAUDE_PROOF_STORE`` or ``~/.cache/claude-proof``."""
    return Path(os.environ.get("CLAUDE_PROOF_STORE") or Path.home() / ".cache" / "claude-proof")


def mathlib_revision(project: Path) -> str:
    """The Mathlib commit that ``project``'s ``lake-manifest.json`` pins."""
    try:
        manifest = json.loads((project / "lake-manifest.json").read_text(encoding="utf-8"))
        revisions = [p["rev"] for p in manifest["packages"] if p.get("name") == "mathlib"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ProofError(f"{project / 'lake-manifest.json'} cannot be read as a Lake manifest") from None
    if len(revisions) != 1 or not isinstance(revisions[0], str) or len(revisions[0]) < 12:
        raise ProofError(f"{project / 'lake-manifest.json'} does not pin one Mathlib revision")
    return revisions[0]


def store_for(revision: str) -> Path:
    return store_root() / f"mathlib-{revision[:12]}"


def project_of(path: Path) -> Path:
    """The Lean project that holds ``path``: the nearest folder above it with ``lakefile.toml``."""
    for folder in [path.resolve().parent, *path.resolve().parents]:
        if (folder / "lakefile.toml").is_file():
            return folder
    raise ProofError(f"{path} is not inside a Lean project (no lakefile.toml above it)")


def refuse_inside_claude_code(action: str) -> None:
    """Some steps are the user's: Claude Code sets ``CLAUDECODE`` in the commands it runs."""
    if os.environ.get("CLAUDECODE"):
        raise ProofError(f"{action} is for your own terminal, outside Claude Code (CLAUDECODE is set here)")
