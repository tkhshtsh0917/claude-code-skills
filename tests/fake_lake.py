"""A stand-in for ``lake`` in the proof bundle's tests: it reads directives from the file it is asked to check.

``-- FAKE-OUT: <line>`` lines are printed, ``-- FAKE-EXIT: <n>`` sets the exit code, and
unless ``-- FAKE-NO-AXIOMS`` is present it prints the standard axioms of ``claim``.
``new proofs math`` makes a project that pins ``$FAKE_MATHLIB_REV``.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

REVISION = os.environ.get("FAKE_MATHLIB_REV", "0123456789abcdef0123")


def new_project() -> None:
    project = Path("proofs")
    (project / ".lake" / "packages" / "mathlib").mkdir(parents=True)
    (project / ".lake" / "packages" / "mathlib" / "Mathlib.olean").write_text("built\n")
    (project / "lean-toolchain").write_text("leanprover/lean4:v4.37.0\n")
    (project / "lakefile.toml").write_text('name = "proofs"\n')
    (project / ".gitignore").write_text("/.lake\n")
    manifest = {"name": "proofs", "packages": [{"name": "mathlib", "rev": REVISION}]}
    (project / "lake-manifest.json").write_text(json.dumps(manifest))


def check(path: str) -> int:
    text = Path(path).read_text(encoding="utf-8")
    assert text.rstrip().endswith("#print axioms claim"), "the checker must add its lines at the end"
    for line in re.findall(r"-- FAKE-OUT: (.*)", text):
        print(line)
    if "-- FAKE-NO-AXIOMS" not in text:
        print("'claim' depends on axioms: [propext, Classical.choice, Quot.sound]")
    codes = re.findall(r"-- FAKE-EXIT: (\d+)", text)
    return int(codes[0]) if codes else 0


def main() -> int:
    args = sys.argv[1:]
    if args[:1] and args[0].startswith("+"):
        args = args[1:]
    if args[:3] == ["new", "proofs", "math"]:
        new_project()
        return 0
    if args[:2] == ["env", "lean"]:
        return check(args[2])
    return 0  # exe cache get, build


if __name__ == "__main__":
    sys.exit(main())
