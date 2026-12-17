"""The parts of a proof file and its approval lock (see ``proof_check.py``).

A proof file starts with the claim: imports, the definitions being compared and
``def Claim : Prop``, ending with a line ``-- END CLAIM``. The proof follows:
``theorem claim : Claim``. The user approves the claim by locking it: the lock keeps a
hash of everything up to the end marker, so any change to the imports, the definitions
or the statement shows. The proof part may change freely.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

from lean_tools import ProofError

END = "-- END CLAIM"
# Words that would let a file pass without a full proof checked by Lean's kernel.
FORBIDDEN = ("sorry", "admit", "axiom", "unsafe", "implemented_by", "extern", "native_decide", "skipKernelTC", "#exit")
_WORD = re.compile(r"#?[A-Za-z_][A-Za-z0-9_.']*")


def split(text: str) -> tuple[str, str]:
    """The claim (through the end marker's line) and the proof after it."""
    lines = text.splitlines(keepends=True)
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(ends) != 1:
        raise ProofError(f"a proof file needs exactly one line '{END}' after the claim; found {len(ends)}")
    claim = "".join(lines[: ends[0] + 1])
    if not re.search(r"(?m)^def Claim\s*:\s*Prop\b", claim):
        raise ProofError("the claim must define 'def Claim : Prop' at the top level, before the end marker")
    return claim, "".join(lines[ends[0] + 1 :])


def forbidden(text: str) -> list[str]:
    """The forbidden words in ``text`` outside comments, in order of first use."""
    found: list[str] = []
    for word in _WORD.findall(_without_comments(text)):
        name = word.split(".")[-1]
        for bad in FORBIDDEN:
            if (word == bad or name == bad or bad in word.split(".")) and bad not in found:
                found.append(bad)
    return found


def _without_comments(text: str) -> str:
    """``text`` with ``--`` line comments and nested ``/- -/`` block comments removed."""
    out, depth, i = [], 0, 0
    while i < len(text):
        pair = text[i : i + 2]
        if pair == "/-":
            depth, i = depth + 1, i + 2
        elif pair == "-/" and depth:
            depth, i = depth - 1, i + 2
        elif depth:
            i += 1
        elif pair == "--":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def lock_path(proof: Path) -> Path:
    return proof.with_name(proof.stem + ".claim-lock.json")


def digest(claim: str) -> str:
    return hashlib.sha256(claim.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def approval(proof: Path, claim: str) -> str:
    """``approved``, ``changed since approval`` or ``not approved``."""
    path = lock_path(proof)
    if not path.exists() and not path.is_symlink():
        return "not approved"
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "lock cannot be read"
    return "approved" if lock.get("sha256") == digest(claim) else "changed since approval"


def write_lock(proof: Path, claim: str, revise: bool) -> dict[str, Any]:
    """Lock ``claim``; an existing lock is replaced only with ``revise``, which counts the revision."""
    path = lock_path(proof)
    previous: dict[str, Any] = {}
    if path.exists() or path.is_symlink():
        if not revise:
            raise ProofError(f"{path} exists; a change to an approved claim needs --revise")
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ProofError(f"{path} cannot be read; restore it from git rather than replacing it") from None

    lock = {
        "sha256": digest(claim),
        "locked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "revisions": int(previous.get("revisions", -1)) + 1,
    }
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(temporary, "x", encoding="utf-8") as handle:
        handle.write(json.dumps(lock, indent=2) + "\n")
    temporary.replace(path)  # replaces a link itself, never what it points to
    return lock
