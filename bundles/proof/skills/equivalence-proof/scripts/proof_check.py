#!/usr/bin/env python3
"""Check a proof file with Lean, offline, and say whether its claim is proved and approved.

    proof_check.py check FILE [--timeout 900]
    proof_check.py status FILE
    proof_check.py lock FILE [--revise]        in your own terminal, after reading the claim

``check`` copies FILE into the project's ``.lake/proof-check/``, adds
``example : Claim := claim`` and ``#print axioms claim``, and runs ``lake env lean`` on
the copy: only that file is checked, against the Mathlib already built in the shared
store, so nothing is downloaded or rebuilt. "Proved" needs no error, no forbidden
word (``sorry``, ``axiom`` and the like), and no axiom beyond Lean's standard three.
"Approved" needs the claim to match the hash that ``lock`` recorded.

Exit code 0: proved and approved; 2: proved, not approved; 1: not proved.
Run with ``python3 -I`` (Python 3.9+, standard library only).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves the script's folder out

from claim_file import approval, forbidden, split, write_lock  # noqa: E402
from lean_tools import ProofError, find_lake, project_of, refuse_inside_claude_code  # noqa: E402

STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
CHECK_LINES = "\n\n-- added by proof_check.py\nexample : Claim := claim\n#print axioms claim\n"
_DEPENDS = re.compile(r"'claim' depends on axioms: \[([^\]]*)\]")
_ERROR = re.compile(r":\d+:\d+: error")


def check(proof: Path, timeout: float) -> int:
    text = proof.read_text(encoding="utf-8")
    claim, _ = split(text)
    project = project_of(proof)
    copy = project / ".lake" / "proof-check" / proof.name
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.unlink(missing_ok=True)
    copy.write_text(text + CHECK_LINES, encoding="utf-8")

    try:
        done = subprocess.run(
            [find_lake(), "env", "lean", str(copy)], cwd=project, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise ProofError(f"Lean did not finish within {timeout:g} s") from None
    output = done.stdout + done.stderr

    reasons = _problems(text, done.returncode, output)
    state = approval(proof, claim)
    print(output.rstrip().replace(str(copy), str(proof)))
    print()
    print(f"proof: {'proved' if not reasons else 'NOT proved'}")
    for reason in reasons:
        print(f"- {reason}")
    print(f"claim: {state}")
    return 1 if reasons else (0 if state == "approved" else 2)


def _problems(text: str, code: int, output: str) -> list[str]:
    found = [f"the file uses '{word}'" for word in forbidden(text)]
    if code != 0 or _ERROR.search(output):
        found.append(f"Lean reported errors (exit code {code})")

    axioms = _DEPENDS.search(output)
    if axioms:
        extra = sorted({name.strip() for name in axioms.group(1).split(",")} - STANDARD_AXIOMS - {""})
        found += [f"the proof depends on the axiom {name}" for name in extra]
    elif "'claim' does not depend on any axioms" not in output:
        found.append("Lean did not report the axioms of 'claim', so the check did not run to the end")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("check", "status", "lock"):
        action = actions.add_parser(name)
        action.add_argument("file", type=Path)
        if name == "check":
            action.add_argument("--timeout", type=float, default=900.0)
        if name == "lock":
            action.add_argument("--revise", action="store_true", help="replace an earlier approval")
    args = parser.parse_args()

    try:
        if args.action == "check":
            sys.exit(check(args.file, args.timeout))
        claim, _ = split(args.file.read_text(encoding="utf-8"))
        if args.action == "status":
            print(f"claim: {approval(args.file, claim)}")
            return
        refuse_inside_claude_code("approving a claim")
        lock = write_lock(args.file, claim, args.revise)
        print(f"locked the claim of {args.file} (revision {lock['revisions']})")
    except (ProofError, OSError) as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
