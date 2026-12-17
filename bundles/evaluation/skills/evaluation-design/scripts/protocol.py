#!/usr/bin/env python3
"""Lock an evaluation protocol, so that its rules cannot move after results are seen.

A suite folder holds ``protocol.md`` (what is measured and why, in prose) and
``protocol.json`` (what the scripts need):

    {"primary": "nDCG@10", "measures": ["nDCG@10", "R@100"], "baseline": "bm25",
     "alpha": 0.05, "min_effect": 0.01, "test": "randomization",
     "dev": {"qrels": "dev.qrels"},
     "confirm": {"qrels": "~/eval-holdout/my-project/confirm.qrels"},
     "frozen": ["queries.dev.tsv"]}

``lock`` records the SHA-256 of both protocol files, the qrels and the frozen
files in ``protocol.lock``. Locking is your commitment, so run it in your own
terminal: ``lock`` refuses to run in a process that Claude Code started. A
change after the lock needs ``lock --revise``, which counts revisions.

Run with ``python3 -I`` (Python 3.9+, standard library only):

    protocol.py lock   <suite> [--revise]
    protocol.py status <suite> [--confirm]   # exit 0 only if locked and unchanged
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves the script's folder out

from protocol_files import (  # noqa: E402
    ProtocolError,
    digest,
    load_protocol,
    lock_state,
    refuse_inside_claude_code,
    replace_file,
    resolve,
    tracked,
)


def cmd_lock(suite: Path, revise: bool) -> int:
    """Write ``protocol.lock``; refuse to replace a lock unless ``revise`` is set."""
    refuse_inside_claude_code("locking a protocol")
    protocol = load_protocol(suite)
    previous = lock_state(suite, protocol, confirm=False)
    if previous.locked_at and not revise:
        print("already locked; a change after the lock needs: protocol.py lock <suite> --revise", file=sys.stderr)
        return 1
    if not previous.locked_at and _present(suite / "protocol.lock"):
        # A damaged lock is not a first lock: replacing it would lose its date and revision count.
        print(
            "protocol.lock exists but cannot be read: restore it from git, or move it aside to start"
            " over (its revision count is then lost, so say so in the report)",
            file=sys.stderr,
        )
        return 1

    if _same_qrels(suite, protocol):
        print("the dev and confirm qrels are the same file: the confirm split must be held out", file=sys.stderr)
        return 1
    try:
        hashes = {label: digest(path) for label, path in tracked(suite, protocol).items()}
    except OSError as exc:
        print(
            f"cannot read {exc.filename}: run the lock in your own terminal, where every file is readable",
            file=sys.stderr,
        )
        return 1
    revisions = previous.revisions + 1 if previous.locked_at else 0
    lock = {"version": 1, "locked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "revisions": revisions}
    replace_file(suite / "protocol.lock", json.dumps({**lock, "files": hashes}, indent=2) + "\n")
    print(f"locked {len(hashes)} files" + (f" (revision {revisions})" if revisions else ""))
    return 0


def _same_qrels(suite: Path, protocol: dict) -> bool:
    """True when the dev and confirm qrels name one file, however the paths are spelled (links, ``..``)."""
    if not protocol.get("confirm"):
        return False
    dev, confirm = (resolve(suite, protocol[split]["qrels"]) for split in ("dev", "confirm"))
    try:
        return os.path.samefile(dev, confirm)
    except OSError:
        return os.path.realpath(dev) == os.path.realpath(confirm)  # the digest step reports a missing file


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def cmd_status(suite: Path, confirm: bool) -> int:
    """Say whether the suite is locked and unchanged."""
    if confirm:
        refuse_inside_claude_code("checking the confirm files")
    state = lock_state(suite, load_protocol(suite), confirm=confirm)
    if not state.locked_at:
        damaged = _present(suite / "protocol.lock")
        print("protocol.lock cannot be read" if damaged else "not locked", end=": results are exploratory\n")
        return 1

    print(f"locked at {state.locked_at}, revised {state.revisions} times")
    for label in state.changed:
        print(f"changed since the lock: {label}")
    for label in state.unchecked:
        print(f"not checked (needs --confirm in your own terminal): {label}")
    return 0 if state.intact else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    lock = commands.add_parser("lock")
    lock.add_argument("suite", type=Path)
    lock.add_argument("--revise", action="store_true", help="replace an existing lock and count the revision")
    status = commands.add_parser("status")
    status.add_argument("suite", type=Path)
    status.add_argument("--confirm", action="store_true", help="also check the confirm files")
    args = parser.parse_args()

    try:
        sys.exit(cmd_lock(args.suite, args.revise) if args.command == "lock" else cmd_status(args.suite, args.confirm))
    except ProtocolError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
