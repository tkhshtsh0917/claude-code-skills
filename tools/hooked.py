"""Hold back a skill with hooks unless every file its hooks could run is the bundle's.

A skill's hooks run its own scripts with the user's access while the skill is active. If an
older or unrelated file, or a link, stays at one of those paths, installing the new
``SKILL.md`` would make its hook run that file instead; so would a file the bundle does not
ship (from a partial copy of this repository, say) that the scripts import. Such a skill is
held as a whole: none of its files is added, replaced or removed, so an installed version
stays complete and keeps its own hooks.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from install_files import Copy, skipped

_BLOCKING = ("conflict", "link", "source link")
_WRITES = ("add", "replace")
_HOOK_PATH = re.compile(r"(?:\.claude/skills/[^/\"' ]+|\$\{CLAUDE_SKILL_DIR\})/([^\"' ]+)")


def hold_hooked(copies: list[Copy], extra: list[Path], updating: bool) -> tuple[list[Copy], list[Path], list[str]]:
    """Mark every write in a held skill ``held`` and keep its extra files; say why each skill is held.

    With ``updating``, extra files would be removed, so they do not hold a skill back.
    """
    reasons = {}
    for skill_md in (c for c in copies if c.target.name == "SKILL.md" and _has_hooks(c.source)):
        skill = skill_md.target.parent
        reason = _reason(skill, [c for c in copies if _skill(c.target) == skill], updating)
        if reason:
            reasons[skill] = reason

    held = [replace(c, action="held") if _skill(c.target) in reasons and c.action in _WRITES else c for c in copies]
    kept = [path for path in extra if _skill(path) not in reasons]
    notes = [
        f"hold {skill}: {why}; nothing in it is changed, and the hooks of a SKILL.md already there still run"
        " the files there: check them"
        for skill, why in reasons.items()
    ]
    return held, kept, notes


def _reason(skill: Path, copies: list[Copy], updating: bool) -> str:
    """Why the hooks of ``skill`` could run a file that is not the bundle's, or ''."""
    blocking = [c.target.name for c in copies if c.action in _BLOCKING]
    if blocking:
        return f"{blocking[0]} is not the bundle's file (resolve the files listed above)"
    shipped = {c.target for c in copies}
    skill_md = next(c.source for c in copies if c.target.name == "SKILL.md")
    missing = [name for name in _hook_files(skill_md) if skill / name not in shipped]
    if missing:
        return f"the bundle does not ship {missing[0]}, which its hooks run"
    present = sorted(p for p in skill.rglob("*") if p.is_file() and not skipped(p)) if skill.is_dir() else []
    unknown = [p.relative_to(skill) for p in present if p not in shipped]
    return f"{unknown[0]} is not one of the bundle's files" if unknown and not updating else ""


def _hook_files(skill_md: Path) -> list[str]:
    """The files of its own folder that a skill's hook commands name."""
    return sorted(set(_HOOK_PATH.findall(_front_matter(skill_md))))


def _skill(target: Path) -> Path | None:
    """The skill folder (``.../skills/<name>``) that ``target`` belongs to."""
    parts = target.parts
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] == "skills":
            return Path(*parts[: i + 2])
    return None


def _has_hooks(skill_md: Path) -> bool:
    """True if the front matter of ``skill_md`` declares hooks."""
    return any(line.startswith("hooks:") for line in _front_matter(skill_md).splitlines())


def _front_matter(skill_md: Path) -> str:
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines))
    return "\n".join(lines[1:end])
