"""Check the front matter of skills and agents before they ship.

Claude Code silently ignores keys it does not know, so a misspelled key (for
example ``disallowed-tools`` in an agent, where the key is ``disallowedTools``)
would quietly change what a skill or agent may do. This check fails on unknown
keys, on names that do not match their folder or file, on descriptions that
are missing or longer than the portable limit of 1,024 characters, on agents
without an explicit ``tools`` list (an agent without one gets every tool), and
on unquoted values that a YAML parser would reject or cut short (a colon
followed by a space, or a ``#`` after a space). Rules under ``rules/`` need
no front matter; if they have one, ``paths`` is its only key, because a rule
with broken front matter would quietly load in every session. It reads the
front matter with the standard library only, so it is a lint, not a full YAML
parser.

Usage: python3 -I .template/check_frontmatter.py <dir> [<dir> ...]
Each <dir> may contain skills/<name>/SKILL.md, agents/<name>.md and rules/**/*.md.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SKILL_KEYS = {
    "name", "description", "when_to_use", "argument-hint", "arguments", "disable-model-invocation",
    "user-invocable", "allowed-tools", "disallowed-tools", "model", "effort", "context", "agent",
    "background", "hooks", "paths", "shell", "metadata", "license", "compatibility",
}  # fmt: skip
AGENT_KEYS = {
    "name", "description", "tools", "disallowedTools", "model", "permissionMode", "maxTurns",
    "autoCompactWindow", "skills", "mcpServers", "hooks", "memory", "background", "omitClaudeMd",
    "effort", "isolation", "color", "initialPrompt", "experimental",
}  # fmt: skip
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_TOP_KEY = re.compile(r"^([A-Za-z_][\w-]*):(.*)$")
_UNSAFE = re.compile(r":(\s|$)|\s#")  # ends the scalar early or starts a mapping or a comment


def front_matter(text: str) -> dict[str, str] | None:
    """Top-level keys and their values (folded blocks joined), or None without front matter."""
    if not text.startswith("---\n") or "\n---\n" not in text:
        return None
    lines = text[4 : text.index("\n---\n")].splitlines()
    values: dict[str, str] = {}
    key = ""
    for line in lines:
        match = _TOP_KEY.match(line)
        if match:
            key = match.group(1)
            value = match.group(2).strip()
            values[key] = "" if value in (">", ">-", "|", "|-") or value.startswith("#") else value
        elif key and line.startswith((" ", "\t")) and not line.strip().startswith("#"):
            # A folded description, or a block list such as tools: followed by "  - Read".
            values[key] = (values[key] + " " + line.strip().removeprefix("- ")).strip()
    return values


def stray_lines(text: str) -> list[str]:
    """Indented lines before the first key, which a top-level key check would skip."""
    lines = text[4 : text.index("\n---\n")].splitlines()
    first_key = next((i for i, line in enumerate(lines) if _TOP_KEY.match(line)), len(lines))
    return [line for line in lines[:first_key] if line.strip() and not line.strip().startswith("#")]


def unsafe_plain_values(text: str) -> list[str]:
    """Top-level keys whose unquoted one-line value is not a safe YAML plain scalar."""
    keys = []
    for line in text[4 : text.index("\n---\n")].splitlines():
        match = _TOP_KEY.match(line)
        value = match.group(2).strip() if match else ""
        if value and value[0] not in "\"'[{>|" and (_UNSAFE.search(value) or value[0] in "*&!%@`"):
            keys.append(match.group(1) if match else "")
    return keys


def check_file(path: Path, expected_name: str, allowed: set[str], agent: bool) -> list[str]:
    """Problems in one SKILL.md or agent file."""
    text = path.read_text(encoding="utf-8")
    meta = front_matter(text)
    if meta is None:
        return [f"{path}: no front matter"]

    problems = [f"{path}: unknown key {key!r}" for key in sorted(set(meta) - allowed)]
    problems += [f"{path}: line outside any key: {line.strip()!r}" for line in stray_lines(text)]
    problems += [
        f"{path}: put the value of {key!r} in quotes (YAML would misread it)" for key in unsafe_plain_values(text)
    ]
    name = meta.get("name", "").strip("\"'")
    if name != expected_name or not _NAME.fullmatch(name) or len(name) > 64:
        problems.append(f"{path}: name must be {expected_name!r} in lower-case words joined by hyphens")
    if "claude" in name or "anthropic" in name:
        problems.append(f"{path}: name must not contain 'claude' or 'anthropic'")
    description = meta.get("description", "").strip("\"'")
    if not description or len(description) > 1024:
        problems.append(f"{path}: description must have 1 to 1,024 characters (has {len(description)})")
    if agent and not meta.get("tools"):
        problems.append(f"{path}: agents must list their tools explicitly")
    return problems


def check_rule(path: Path) -> list[str]:
    """Problems in one rule file: front matter is optional and may only set ``paths``."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return []
    meta = front_matter(text)
    if meta is None:
        return [f"{path}: front matter is not closed with a '---' line"]
    problems = [f"{path}: unknown key {key!r} (rules take only 'paths')" for key in sorted(set(meta) - {"paths"})]
    problems += [f"{path}: line outside any key: {line.strip()!r}" for line in stray_lines(text)]
    return problems + [f"{path}: put the value of {key!r} in quotes" for key in unsafe_plain_values(text)]


def check_dir(root: Path) -> list[str]:
    """Problems in every skill, agent and rule under ``root``."""
    problems = []
    for skill in sorted(root.glob("skills/*/SKILL.md")):
        problems += check_file(skill, skill.parent.name, SKILL_KEYS, agent=False)
    for agent in sorted(root.glob("agents/*.md")):
        problems += check_file(agent, agent.stem, AGENT_KEYS, agent=True)
    for rule in sorted(root.glob("rules/**/*.md")):
        problems += check_rule(rule)
    return problems


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    problems = [p for root in sys.argv[1:] for p in check_dir(Path(root))]
    print("\n".join(problems) if problems else "front matter ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
