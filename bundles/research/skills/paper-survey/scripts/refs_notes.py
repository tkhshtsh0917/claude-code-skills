"""Session state, note front matter and the completeness check for a paper survey.

State lives in ``<project>/.paper-survey/<session>/``: ``state.json`` (notes
directory, question, status), ``candidates.json`` written by the survey and
``resolved.json`` written by ``refs.py resolve``. Notes may live anywhere,
e.g. in an Obsidian vault, and are written by Claude with the front matter
that ``refs.py resolve`` prints; ``check`` compares them with resolved.json.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

ACCEPTED = ("confirmed", "probable")
READ_DEPTHS = ("full", "abstract", "snippet")
FIELDS = ("title", "authors", "year", "venue", "doi", "arxiv_id", "url", "verified_by", "match_score", "status")

_WIKILINK = re.compile(r"\[\[([^\]|#]+)")
_PAPER_NOTE = re.compile(r"^(\d{4}|nd)-[a-z0-9]+-")  # the shape of the names from note_name()
_ARXIV = re.compile(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b")
_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\]\)>\"']+)", re.IGNORECASE)


def state_dir(project: Path, session: str) -> Path:
    """Return the working directory of one survey session."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        raise ValueError(f"unexpected session id: {session!r}")
    return project / ".paper-survey" / session


def load_json(path: Path) -> Any:
    """Read a JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    """Write a JSON file in one step, creating its directory, so a crash cannot leave half a file.

    The temporary file is created new (never an existing name or link), and the rename
    replaces a link at ``path`` instead of writing through it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def slug(text: str, words: int = 6) -> str:
    """Lower-case ASCII slug of the first few words, or "" if none survive."""
    parts = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(parts[:words])


def note_name(found: dict[str, Any]) -> str:
    """Base file name for a paper note: <year>-<first author>-<title words>.md."""
    authors = [a for a in found.get("authors") or [] if isinstance(a, str) and a.strip()]
    first = slug((authors[0].split(",")[0].split() or [""])[-1], 1) if authors else ""
    title = slug(found.get("title") or "") or slug(found.get("arxiv_id") or found.get("doi") or "untitled", 4)
    return f"{found.get('year') or 'nd'}-{first or 'anon'}-{title}.md"


def note_names(resolved: list[dict[str, Any]]) -> list[str | None]:
    """The note file name of each accepted result (None for the others), unique per paper.

    Two different papers can share year, first author and the first title
    words; a later one then gets its identifier appended, and a number if
    that is taken as well. The same paper found twice keeps one note.
    """
    names: list[str | None] = []
    owners: dict[str, tuple[str, str, str]] = {}
    for result in resolved:
        found = result.get("found")
        if result.get("status") not in ACCEPTED or not found:
            names.append(None)
            continue
        identity = (found.get("doi") or "", found.get("arxiv_id") or "", found.get("title") or "")
        base = note_name(found)[: -len(".md")]
        identifier = slug(found.get("arxiv_id") or found.get("doi") or "", 8)
        choices = [base] + ([f"{base}-{identifier}"] if identifier else [])
        choices += [f"{choices[-1]}-{number}" for number in range(2, len(resolved) + 3)]
        name = next(f"{choice}.md" for choice in choices if owners.get(f"{choice}.md", identity) == identity)
        owners[name] = identity
        names.append(name)
    return names


def record_fields(result: dict[str, Any]) -> dict[str, Any]:
    """The front matter values that come from the database record, in the order of ``FIELDS``."""
    found = result["found"]
    values = dict(found, verified_by=found.get("source", ""), match_score=result["score"], status=result["status"])
    return {key: values.get(key, "") for key in FIELDS}


def listed_title(result: dict[str, Any]) -> str:
    """The title to print for one candidate: the record's when it was accepted, otherwise the cited one.

    A rejected candidate still carries its closest record, which is another work;
    printing that title would name a paper that was not the one looked for.
    """
    accepted = result["found"] and result["status"] != "not_found"
    title = result["found"]["title"] if accepted else result["cited"].get("title")
    return title or "(no title)"


def front_matter(result: dict[str, Any]) -> str:
    """YAML front matter for an accepted reference (JSON scalars are valid YAML)."""
    lines = [f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in record_fields(result).items()]
    return "---\n" + "\n".join(lines) + '\nread_depth: "TODO: full, abstract or snippet"\n---\n'


def parse_front_matter(text: str) -> dict[str, Any]:
    """Read the simple ``key: <JSON value>`` front matter written by ``front_matter``."""
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return {}
    block = text[4 : text.index("\n---\n", 4)]
    values: dict[str, Any] = {}
    for line in block.splitlines():
        key, sep, raw = line.partition(":")
        if sep and key.strip():
            try:
                values[key.strip()] = json.loads(raw.strip())
            except ValueError:
                values[key.strip()] = raw.strip()
    return values


def _identifiers(text: str) -> set[str]:
    return {m.lower() for m in _ARXIV.findall(text)} | {m.lower().rstrip(".,;") for m in _DOI.findall(text)}


def check(state: dict[str, Any], resolved: list[dict[str, Any]]) -> list[str]:
    """Return every problem that keeps the survey from being complete."""
    notes_dir = Path(state["notes_dir"])
    if os.path.realpath(notes_dir) != str(notes_dir):  # start stored the real path, so a link has appeared
        return [f"{notes_dir} or a folder above it has become a symbolic link; the check does not follow links"]
    accepted = [(r, name) for r, name in zip(resolved, note_names(resolved)) if name]
    known = set().union(*(_identifiers(json.dumps(r["found"])) for r, _ in accepted)) if accepted else set()
    papers = {name[: -len(".md")] for _, name in accepted}
    problems, depths = _depth_conflicts(accepted)
    for result, name in accepted:
        problems += _check_note(notes_dir / name, result, known, papers, depths.get(name))

    if Path(state["survey_note"]).name != state["survey_note"] or state["survey_note"] in ("", ".", ".."):
        return problems + ["the survey note in the state is not a plain file name"]
    survey = notes_dir / state["survey_note"]
    if not survey.exists() and not survey.is_symlink():
        return problems + [f"missing survey note {survey}"]
    text, refused = _read_note(survey)
    if refused:
        return problems + [refused]
    return problems + _check_survey(survey.name, text, papers, notes_dir, known)


def _depth_conflicts(accepted: list[tuple[dict[str, Any], str]]) -> tuple[list[str], dict[str, str | None]]:
    """Candidates that turned out to be one paper must agree on how it was read.

    Returns the conflicts, and the depth each note must state (None where they conflict:
    no note could satisfy both, so only the conflict is reported).
    """
    seen: dict[str, set[str]] = {}
    for result, name in accepted:
        depth = (result.get("cited") or {}).get("read_depth")
        seen.setdefault(name, set()).update([depth] if depth in READ_DEPTHS else [])
    problems = [
        f"{name}: candidates for this one paper were read at different depths ({', '.join(sorted(found))});"
        " keep one candidate in candidates.json and run resolve again"
        for name, found in seen.items()
        if len(found) > 1
    ]
    return problems, {name: (next(iter(found)) if len(found) == 1 else None) for name, found in seen.items()}


def _check_survey(name: str, text: str, papers: set[str], notes_dir: Path, known: set[str]) -> list[str]:
    """The survey must link every verified paper note, and no paper note that was not verified now."""
    links = {link.strip() for link in _WIKILINK.findall(text)}
    others = {path.stem for path in notes_dir.glob("*.md")}
    problems = [f"{name}: no link to the verified paper note [[{paper}]]" for paper in sorted(papers - links)]
    problems += _unverified_papers(name, text, papers)
    for link in sorted(links - papers):
        if not _looks_like_paper(link) and link not in others:
            problems.append(f"{name}: link [[{link}]] has no note")
    return problems + [f"{name}: unverified identifier {i}" for i in sorted(_identifiers(text) - known)]


def _unverified_papers(name: str, text: str, papers: set[str]) -> list[str]:
    """Links in ``text`` shaped like paper notes that were not verified in this survey."""
    links = {link.strip() for link in _WIKILINK.findall(text)}
    return [
        f"{name}: [[{link}]] looks like a paper note but was not verified in this survey"
        for link in sorted(links - papers)
        if _looks_like_paper(link)
    ]


def _looks_like_paper(link: str) -> bool:
    """A link whose last part is shaped like a paper note's name (``papers/2024-x-y`` too)."""
    return bool(_PAPER_NOTE.match(link.rsplit("/", 1)[-1]))


def _check_note(path: Path, result: dict[str, Any], known: set[str], papers: set[str], scouted: Any) -> list[str]:
    if not path.exists() and not path.is_symlink():
        return [f"missing note {path.name} for {result['found']['title']!r}"]
    text, refused = _read_note(path)
    if refused:
        return [refused]
    meta = parse_front_matter(text)
    problems = [
        f"{path.name}: {key} differs from the database record"
        for key, value in record_fields(result).items()
        if meta.get(key) != value
    ]
    if meta.get("read_depth") not in READ_DEPTHS:
        problems.append(f"{path.name}: read_depth must be one of {', '.join(READ_DEPTHS)}")
    elif scouted in READ_DEPTHS and meta.get("read_depth") != scouted:
        problems.append(f"{path.name}: read_depth is {meta.get('read_depth')}, but the scout read {scouted}")
    problems += _unverified_papers(path.name, text, papers)
    if "TODO" in text:
        problems.append(f"{path.name}: TODO left in the note")
    problems += [f"{path.name}: unverified identifier {i}" for i in sorted(_identifiers(text) - known)]
    return problems


def _read_note(path: Path) -> tuple[str, str]:
    """The text of a note in the notes folder itself, or why it was not read.

    A note that is a symbolic link is not opened: its content could come from any file and
    would end up in the hook's message. Nor is a note that is not UTF-8 text.
    """
    if path.is_symlink() or not path.is_file():
        return "", f"{path.name} is a symbolic link or not a regular file; the check does not follow links"
    try:
        return path.read_text(encoding="utf-8"), ""
    except (OSError, UnicodeDecodeError) as exc:
        return "", f"{path.name} could not be read ({type(exc).__name__})"
