"""Read the bundles under ``bundles/``: what each one ships and what it needs.

A bundle is a folder with ``bundle.json`` and any of ``skills/``, ``agents/`` and
``rules/``, laid out as they go under ``.claude/``. ``bundle.json`` says:

    {"description": "...", "scopes": ["project", "user"],
     "gitignore": [".paper-survey/"], "hosts": ["export.arxiv.org"], "python": ["scipy"],
     "retired": ["skills/old-name"]}

``scopes`` says where the bundle may go: a project's ``.claude/`` or ``~/.claude/``.
The other keys are optional: entries the project's ``.gitignore`` needs, hosts the
bundle's scripts reach, packages its scripts import, and skills, agents or rules that
earlier versions shipped and this one dropped (paths under ``.claude/``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1] / "bundles"
CONTENTS = ("skills", "agents", "rules")
SCOPES = ("project", "user")
LISTS = ("gitignore", "hosts", "python", "retired")


@dataclass(frozen=True)
class Bundle:
    """One bundle and what ``bundle.json`` says about it."""

    name: str
    path: Path
    description: str
    scopes: tuple[str, ...]
    gitignore: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    python: tuple[str, ...] = ()
    retired: tuple[str, ...] = ()

    @property
    def contents(self) -> list[str]:
        return [name for name in CONTENTS if (self.path / name).is_dir()]


def problems(path: Path) -> list[str]:
    """What is wrong with one bundle folder: its ``bundle.json`` and what else it holds."""
    try:
        meta = json.loads((path / "bundle.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{path}: cannot read bundle.json ({exc})"]
    if not isinstance(meta, dict):
        return [f"{path}/bundle.json: must be a JSON object"]

    found = [
        f"{path}/bundle.json: unknown key {key!r}" for key in sorted(set(meta) - {"description", "scopes", *LISTS})
    ]
    if not isinstance(meta.get("description"), str) or not meta["description"]:
        found.append(f"{path}/bundle.json: 'description' must be a sentence")
    scopes = meta.get("scopes")
    if not isinstance(scopes, list) or not scopes or not set(scopes) <= set(SCOPES):
        found.append(f"{path}/bundle.json: 'scopes' must list 'project', 'user' or both")
    for key in LISTS:
        value = meta.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            found.append(f"{path}/bundle.json: {key!r} must be a list of strings")
    return found + _unexpected_files(path)


def _unexpected_files(path: Path) -> list[str]:
    """Anything besides the three folders, and plugin manifests that would change how Claude Code loads skills."""
    found = [f"{path}/{entry.name}: not part of a bundle" for entry in sorted(path.iterdir())
             if entry.name not in {"bundle.json", *CONTENTS}]  # fmt: skip
    found += [f"{entry}: a plugin manifest under .claude/skills/ loads the folder as a plugin"
              for entry in sorted(path.rglob(".claude-plugin"))]  # fmt: skip
    found += [f"{entry}: a symbolic link; the installer would not copy it" for entry in sorted(path.rglob("*"))
              if entry.is_symlink()]  # fmt: skip
    return found


def load(path: Path) -> Bundle:
    """Read a bundle that :func:`problems` found nothing wrong with."""
    meta: dict[str, Any] = json.loads((path / "bundle.json").read_text(encoding="utf-8"))
    lists = {key: tuple(meta.get(key, [])) for key in LISTS}
    return Bundle(path.name, path, meta["description"], tuple(meta["scopes"]), **lists)


def available(root: Path = ROOT) -> dict[str, Bundle]:
    """Every valid bundle under ``root`` by name; a broken one raises ``ValueError``."""
    folders = sorted(path for path in root.iterdir() if path.is_dir()) if root.is_dir() else []
    found = [problem for path in folders for problem in problems(path)]
    if found:
        raise ValueError("\n".join(found))
    return {path.name: load(path) for path in folders}
