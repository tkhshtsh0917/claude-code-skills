"""Hold back a skill with hooks when any of its files cannot be installed as shipped.

A skill's hooks run its own scripts with the user's access while the skill is active. If an
older or unrelated file, or a link, stays at one of those paths, installing the new
``SKILL.md`` would make its hook run that file instead. Such a skill's ``SKILL.md`` is
therefore not installed or replaced; the rest of its files are handled as usual.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from install_files import Copy

_BLOCKING = ("conflict", "link", "source link")
_WRITES = ("add", "replace")


def hold_hooked(copies: list[Copy]) -> list[Copy]:
    """``copies`` with the ``SKILL.md`` of each hooked skill that has a blocking file marked ``held``."""
    blocked = {_skill(c.target) for c in copies if c.action in _BLOCKING} - {None}
    return [
        replace(c, action="held")
        if c.target.name == "SKILL.md" and c.action in _WRITES and _skill(c.target) in blocked and _has_hooks(c.source)
        else c
        for c in copies
    ]


def describe(copies: list[Copy]) -> list[str]:
    return [
        f"skip {c.target} (its hooks would run a file that is not the bundle's; resolve the files listed above)"
        for c in copies
        if c.action == "held"
    ]


def _skill(target: Path) -> Path | None:
    """The skill folder (``.../skills/<name>``) that ``target`` belongs to."""
    parts = target.parts
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] == "skills":
            return Path(*parts[: i + 2])
    return None


def _has_hooks(skill_md: Path) -> bool:
    """True if the front matter of ``skill_md`` declares hooks."""
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            return False
        if line.startswith("hooks:"):
            return True
    return False
