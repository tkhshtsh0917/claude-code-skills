#!/usr/bin/env python3
"""Audit an Obsidian vault without changing anything.

Reports links to notes or files that do not exist, notes nothing links to,
note names shared by several notes (their links are ambiguous), empty notes,
and front matter that is unterminated or lacks required keys. Both wikilinks
and Markdown links to files in the vault count. Hidden folders (.obsidian,
.git, .trash and others) are skipped and never read, and so is anything
reached through a symbolic link, which could point into them or out of the vault.

Usage (Python 3.9+, standard library only):
    python3 -I knowledge_audit.py <vault> [--require key,key] [--json]
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

_LINK = re.compile(r"(!?)\[\[([^\]\n]+?)\]\]")
# The destination may hold balanced parentheses, one level deep: [paper](NLP(2025).md).
# A destination in angle brackets may hold spaces, but no line break: [go](<Paper Notes.md>).
_MD_LINK = re.compile(r"(!?)\[[^\]\n]*\]\((?:<([^<>\n]*)>|((?:[^()\s<>]|\([^()\s]*\))+))(?:\s+\"[^\"\n]*\")?\)")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
_KEY = re.compile(r"^([A-Za-z0-9_-]+):", re.MULTILINE)
_LIMIT = 50  # entries per section in the text report


def vault_files(vault: Path) -> list[Path]:
    """All regular files under the vault, relative to it, outside hidden folders and not behind links."""
    root = vault.resolve()
    files = []
    for path in sorted(vault.rglob("*")):
        relative = path.relative_to(vault)
        if any(part.startswith(".") for part in relative.parts) or path.is_symlink() or not path.is_file():
            continue
        if path.resolve() == root / relative:  # otherwise a folder on the way is a symbolic link
            files.append(relative)
    return files


def split_front_matter(text: str) -> tuple[str | None, str, bool]:
    """Return (front matter or None, body, whether a block that opens is closed).

    The block opens with a line ``---`` and closes at the next line that is ``---``; an
    empty block (``---`` right after ``---``) is closed. An unterminated block returns
    ("", text, False).
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return None, text, True
    for index, line in enumerate(lines[1:], 1):
        if line.rstrip("\r\n") == "---":
            return "".join(lines[1:index]), "".join(lines[index + 1 :]), True
    return "", text, False


def link_target(raw: str) -> str:
    """The note or file part of a wikilink: no alias, heading or block reference."""
    return re.split(r"[|#^]", raw, maxsplit=1)[0].strip()


def resolver(files: list[Path]) -> Callable[[str], list[str]]:
    """Return a function that maps a wikilink target to the vault paths it can mean.

    Obsidian matches a bare name anywhere in the vault and a name with folders
    by the end of the path; notes are matched without their ``.md``.
    """
    keys = {path.as_posix(): path.as_posix().lower() for path in files}
    keys.update({path.as_posix(): path.with_suffix("").as_posix().lower() for path in files if path.suffix == ".md"})

    def matches(target: str) -> list[str]:
        key = target.lower().removesuffix(".md").strip("/")
        return [path for path, name in keys.items() if name == key or name.endswith("/" + key)]

    return matches


def markdown_target(note: Path, raw: str, paths: dict[str, str]) -> list[str] | None:
    """The vault file a Markdown link points to; ``None`` for web links and anchors."""
    target = unquote(raw.split("#", 1)[0])
    if not target or _SCHEME.match(raw):
        return None
    relative = posixpath.normpath(posixpath.join(note.parent.as_posix(), target))
    for candidate in (relative, target.lstrip("/")):
        for name in (candidate, candidate + ".md"):
            if name.lower() in paths:
                return [paths[name.lower()]]
    return []


def links(
    note: Path, body: str, matches: Callable[[str], list[str]], paths: dict[str, str]
) -> Iterator[dict[str, Any]]:
    """Every link in ``body`` to something in the vault, with the files it resolves to."""
    text = _CODE.sub("", body)
    for embed, raw in _LINK.findall(text):
        target = link_target(raw)
        if target:  # an empty target is a link to a heading in the same note
            yield {"target": target, "embed": bool(embed), "found": matches(target)}
    for embed, bracketed, plain in _MD_LINK.findall(text):
        raw = bracketed or plain
        found = markdown_target(note, raw, paths)
        if found is not None:
            yield {"target": raw, "embed": bool(embed), "found": found}


def audit(vault: Path, required: list[str]) -> dict[str, Any]:
    """Collect every finding for the vault."""
    files = vault_files(vault)
    notes = [path for path in files if path.suffix == ".md"]
    matches = resolver(files)
    paths = {path.as_posix().lower(): path.as_posix() for path in files}
    inbound: dict[str, set[str]] = defaultdict(set)
    report: dict[str, Any] = {"notes": len(notes), "broken_links": [], "empty": [], "front_matter": []}

    for note in notes:
        text = (vault / note).read_text(encoding="utf-8", errors="replace")
        meta, body, closed = split_front_matter(text)
        if not closed:
            report["front_matter"].append({"note": note.as_posix(), "problem": "unterminated front matter"})
        missing = [key for key in required if key not in set(_KEY.findall(meta or ""))]
        if missing:
            report["front_matter"].append({"note": note.as_posix(), "problem": "missing " + ", ".join(missing)})
        if not body.strip():
            report["empty"].append(note.as_posix())

        for link in links(note, body, matches, paths):
            for found in link["found"]:
                inbound[found].add(note.as_posix())
            if not link["found"]:
                report["broken_links"].append(
                    {"note": note.as_posix(), "target": link["target"], "embed": link["embed"]}
                )

    by_stem: dict[str, list[str]] = defaultdict(list)
    for note in notes:
        by_stem[note.stem.lower()].append(note.as_posix())
    report["orphans"] = [n.as_posix() for n in notes if not (inbound[n.as_posix()] - {n.as_posix()})]
    report["ambiguous_names"] = {stem: found for stem, found in by_stem.items() if len(found) > 1}
    return report


def render(report: dict[str, Any]) -> str:
    """Plain-text report with counts and the first entries of each section."""
    lines = [f"notes: {report['notes']}"]
    sections = [
        ("broken links", [f"{b['note']} -> [[{b['target']}]]" for b in report["broken_links"]]),
        ("orphans (no other note links here)", report["orphans"]),
        ("ambiguous names", [f"{s}: {', '.join(p)}" for s, p in report["ambiguous_names"].items()]),
        ("empty notes", report["empty"]),
        ("front matter", [f"{f['note']}: {f['problem']}" for f in report["front_matter"]]),
    ]
    for title, entries in sections:
        lines.append(f"\n## {title}: {len(entries)}")
        lines += [f"- {entry}" for entry in entries[:_LIMIT]]
        if len(entries) > _LIMIT:
            lines.append(f"- ... {len(entries) - _LIMIT} more (use --json for all)")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vault", type=Path)
    parser.add_argument("--require", default="", help="comma-separated front matter keys every note must have")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args()
    if not (args.vault / ".obsidian").is_dir():
        raise SystemExit(f"{args.vault} has no .obsidian folder; run this on an Obsidian vault")

    required = [key.strip() for key in args.require.split(",") if key.strip()]
    report = audit(args.vault, required)
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render(report))


if __name__ == "__main__":
    main()
