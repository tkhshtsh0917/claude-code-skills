#!/usr/bin/env python3
"""Verify the references of a paper survey and keep it from finishing with unverified ones.

Run with ``python3 -I`` (Python 3.9+, standard library only):

    refs.py start   --project P --session S --notes-dir D --question Q
    refs.py resolve --project P --session S   # candidates.json -> resolved.json, prints front matter
    refs.py check   --project P --session S   # lists what is still missing; exit 1 if anything
    refs.py abandon --project P --session S   # stop enforcing; the survey stays incomplete
    refs.py stop-hook                         # Stop hook: reads the hook event on stdin

One survey is tracked per Claude Code session; ``start`` replaces the previous one.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from refs_lookup import resolve  # noqa: E402
from refs_notes import check, front_matter, listed_title, load_json, note_names, save_json, slug, state_dir  # noqa: E402

PAPER_NOTE = re.compile(r"(\d{4}|nd)-.+\.md$")  # note_name(): <year>-<first author>-<title words>.md


def cmd_start(args: argparse.Namespace) -> int:
    """Create the session state and say where the candidates go.

    A survey that is still open in this session must be finished or abandoned
    first: starting again would clear its resolution and let unverified notes
    through, which only ``abandon`` (asked of the user) may do.
    """
    directory = state_dir(args.project, args.session)
    if _refuse_links(args.project, directory):
        return 1
    if (directory / "state.json").exists() and _still_open(directory):
        print("a survey is still open in this session: finish it (refs.py check) or ask the user", file=sys.stderr)
        print("and run refs.py abandon before starting another one", file=sys.stderr)
        return 1

    notes_dir = (args.project / args.notes_dir).resolve()
    name = slug(args.question) or time.strftime("%H%M%S")  # a question with no ASCII words still gets a unique name
    state = {
        "question": args.question,
        "notes_dir": str(notes_dir),
        "survey_note": f"survey-{time.strftime('%Y%m%d')}-{name}.md",
        "status": "open",
        "existing": _note_times(notes_dir),
    }
    for stale in ("candidates.json", "resolved.json"):  # an earlier survey's results must not pass for this one
        (directory / stale).unlink(missing_ok=True)
    save_json(directory / "state.json", state)
    print(f"candidates file: {directory / 'candidates.json'}")
    print(f"notes directory: {notes_dir}")
    print(f"survey note: {state['survey_note']}")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    """Look up every candidate and print the front matter of the accepted ones."""
    directory = state_dir(args.project, args.session)
    if _refuse_links(args.project, directory):
        return 1
    candidates = load_json(directory / "candidates.json")
    if not isinstance(candidates, list):
        print("candidates.json must hold a JSON array of objects", file=sys.stderr)
        return 1
    results = []
    for index, ref in enumerate(c for c in candidates if isinstance(c, dict)):
        if index:
            time.sleep(args.pause)  # be gentle with the public APIs
        results.append(resolve(ref))
    save_json(directory / "resolved.json", results)

    for result in results:
        print(f"{result['status']:>10} {result['score']:>3}  {listed_title(result)}")
        for error in result["errors"]:
            print(f"{'':>15}lookup error: {error}")
    for result, name in zip(results, note_names(results)):
        if name:
            print(f"\n### {name}\n{front_matter(result)}", end="")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Print what keeps the survey from being complete; mark it complete if nothing does."""
    directory = state_dir(args.project, args.session)
    if _refuse_links(args.project, directory):
        return 1
    state = load_json(directory / "state.json")
    problems = _problems(directory, state)
    if problems:
        print("\n".join(problems))
        return 1
    save_json(directory / "state.json", dict(state, status="complete"))
    print("survey complete: every note matches a verified record")
    return 0


def cmd_abandon(args: argparse.Namespace) -> int:
    """Stop enforcing completeness for this session, even if the state file is damaged."""
    path = state_dir(args.project, args.session) / "state.json"
    if _refuse_links(args.project, path.parent):
        return 1
    try:
        state = load_json(path)
    except (OSError, ValueError):
        state = {}
    save_json(path, dict(state if isinstance(state, dict) else {}, status="abandoned"))
    print("no longer enforced; report the survey as incomplete")
    return 0


def stop_hook() -> int:
    """Block the end of the turn while the session's survey does not pass the check.

    The hook runs outside the sandbox, so it only reads: it writes no file, and it
    refuses to read the survey's state through a symbolic link, since a sandboxed
    command could plant one to point it at a file of the user's.
    A survey that passed earlier is checked again, so a later edit to a note
    is caught too. Only ``abandon`` ends the checking. If the state cannot be
    read, the stop is blocked as well: an unreadable verifier is not a pass.
    Before ``resolve``, a stop is allowed while no paper or survey note has been
    added or changed since ``start``: the scouts may still be searching, and
    there is nothing to verify. Other files in a shared notes folder do not count.
    """
    try:
        event = json.load(sys.stdin)
        project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".")
        directory = state_dir(project, str(event.get("session_id", "")))
    except (ValueError, AttributeError):
        return 0  # not a hook event with a usable session id: no survey to look for
    if not (directory / "state.json").exists() and not (directory / "state.json").is_symlink():
        return 0

    linked = _linked(project, directory)
    try:
        state = {} if linked else load_json(directory / "state.json")
        if not linked and state.get("status") == "abandoned":
            return 0
        if not linked and not (directory / "resolved.json").exists() and not _notes_written(state):
            return 0
        problems = linked or _problems(directory, state)
    except Exception as exc:  # damaged state or notes that cannot be read
        problems = [f"the survey's state could not be checked ({type(exc).__name__})"]  # no content in the message
    if not problems:
        return 0

    reason = "The paper survey is not complete:\n- " + "\n- ".join(problems[:20])
    reason += "\nFix these and run `refs.py check`. To stop without finishing, ask the user, then run"
    reason += " `refs.py abandon` and report the survey as incomplete."
    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


def _linked(project: Path, directory: Path, *more: Path) -> list[str]:
    """The survey's state folders and files that are symbolic links, as problems to report."""
    paths = (project / ".paper-survey", directory, directory / "state.json", directory / "resolved.json", *more)
    return [
        f"{path} is a symbolic link; the hook does not follow links, so remove it"
        for path in paths
        if path.is_symlink()
    ]


def _refuse_links(project: Path, directory: Path) -> bool:
    """Print and return True if a state folder or file is a link: writing or deleting there would reach elsewhere."""
    linked = _linked(project, directory, directory / "candidates.json")
    for problem in linked:
        print(problem.replace("the hook does not follow links", "refs.py does not follow links"), file=sys.stderr)
    return bool(linked)


def _still_open(directory: Path) -> bool:
    """Whether the session's survey is unfinished; a damaged state counts as unfinished."""
    try:
        return load_json(directory / "state.json").get("status") not in ("complete", "abandoned")
    except (ValueError, AttributeError):
        return True


def _note_times(notes_dir: Path) -> dict[str, float]:
    """Modification time of each Markdown file under ``notes_dir``, by relative path.

    Hidden folders (``.obsidian``, ``.git``, ``.trash``) are skipped, and so are
    entries that cannot be read, such as broken symbolic links.
    """
    times = {}
    for path in notes_dir.rglob("*.md") if notes_dir.is_dir() else []:
        relative = path.relative_to(notes_dir)
        if any(part.startswith(".") for part in relative.parts[:-1]):
            continue
        try:
            times[relative.as_posix()] = path.stat().st_mtime
        except OSError:
            continue
    return times


def _notes_written(state: dict) -> bool:
    """Whether a note may have been written since ``start``.

    Any new Markdown file counts, whatever its name or folder. A file that
    already existed counts only if it is a paper note or the survey note and has
    changed, so editing other notes in a shared vault does not block.
    """
    before = state.get("existing", {})
    for name, mtime in _note_times(Path(state["notes_dir"])).items():
        if name not in before:
            return True
        is_note = name == state.get("survey_note") or PAPER_NOTE.match(Path(name).name)
        if is_note and before[name] != mtime:
            return True
    return False


def _problems(directory: Path, state: dict) -> list[str]:
    if not (directory / "resolved.json").exists():
        return ["the references are not resolved yet: run `refs.py resolve`"]
    return check(state, load_json(directory / "resolved.json"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "resolve", "check", "abandon"):
        sub = commands.add_parser(name)
        sub.add_argument("--project", type=Path, default=Path(os.environ.get("CLAUDE_PROJECT_DIR") or "."))
        sub.add_argument("--session", required=True)
        if name == "start":
            sub.add_argument("--notes-dir", default="docs/papers")
            sub.add_argument("--question", required=True)
        if name == "resolve":
            sub.add_argument("--pause", type=float, default=1.0, help="seconds between references")
    commands.add_parser("stop-hook")
    args = parser.parse_args()

    if args.command == "stop-hook":
        return stop_hook()
    handlers = {"start": cmd_start, "resolve": cmd_resolve, "check": cmd_check, "abandon": cmd_abandon}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
