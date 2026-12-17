"""What the README promises about the shipped bundles: agents only read, skills run only when called,
and the paper survey's Stop hook runs its own script and blocks when that script cannot run.

The front matter check only lints keys, so these promises are pinned here one by one.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import BUNDLES

READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "WebSearch", "WebFetch"}
SURVEY = BUNDLES / "research" / "skills" / "paper-survey"
STOP_TARGET = '"${CLAUDE_PROJECT_DIR}/.claude/skills/paper-survey/scripts/refs.py" stop-hook'


def _own(script: str, *subcommands: str) -> list[str]:
    command = f'python3 -I "${{CLAUDE_SKILL_DIR}}/scripts/{script}"'
    return [f"Bash({command} {sub} *)" for sub in subcommands] if subcommands else [f"Bash({command} *)"]


# What each skill may run without a prompt: its own scripts, in these forms, and nothing else.
ALLOWED_TOOLS = {
    "evaluation-design": _own("protocol.py", "status"),
    "knowledge-maintenance": _own("knowledge_audit.py"),
    "performance-analysis": _own("compare_timings.py"),
    "paper-survey": _own("refs.py", "start", "resolve", "check"),
}
NO_ALLOWED_TOOLS = {"design-review", "ml-review"}


def allowed_tools(text: str) -> list[str]:
    """The ``allowed-tools`` entries of a front matter, written inline or as a list."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("allowed-tools:"):
            inline = line.split(":", 1)[1].strip()
            if inline:
                return [inline]
            items = itertools.takewhile(lambda item: item.startswith("  - "), lines[index + 1 :])
            return [item.strip()[2:] for item in items]
    return []


def front_matter(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text.split("---\n", 2)[1]


def stop_command() -> str:
    """The Stop hook's command, unquoted from its YAML single-quoted form."""
    match = re.search(r"^\s+command: '(.*)'$", front_matter(SURVEY / "SKILL.md"), re.MULTILINE)
    assert match, "the paper survey has no Stop hook command"
    return match.group(1).replace("''", "'")


class ShippedBundlesTest(unittest.TestCase):
    def test_agents_have_only_read_only_tools(self) -> None:
        agents = sorted(BUNDLES.glob("*/agents/*.md"))
        self.assertTrue(agents)
        for agent in agents:
            with self.subTest(agent=agent.name):
                line = re.search(r"^tools: (.+)$", front_matter(agent), re.MULTILINE)
                self.assertIsNotNone(line)
                tools = {tool.strip() for tool in line.group(1).split(",")} if line else set()
                self.assertLessEqual(tools, READ_ONLY_TOOLS)

    def test_every_skill_runs_only_when_called(self) -> None:
        skills = sorted(BUNDLES.glob("*/skills/*/SKILL.md"))
        self.assertTrue(skills)
        for skill in skills:
            with self.subTest(skill=skill.parent.name):
                self.assertRegex(front_matter(skill), r"(?m)^disable-model-invocation: true$")

    def test_each_skill_pre_approves_only_its_own_scripts(self) -> None:
        skills = {path.parent.name: path for path in BUNDLES.glob("*/skills/*/SKILL.md")}
        self.assertEqual(set(skills), set(ALLOWED_TOOLS) | NO_ALLOWED_TOOLS)
        for name, path in skills.items():
            with self.subTest(skill=name):
                self.assertEqual(allowed_tools(front_matter(path)), ALLOWED_TOOLS.get(name, []))
                for entry in ALLOWED_TOOLS.get(name, []):
                    script = re.search(r'scripts/([\w.-]+)"', entry)
                    self.assertTrue(script and (path.parent / "scripts" / script.group(1)).is_file(), entry)

    def test_the_survey_hook_is_a_stop_hook(self) -> None:
        lines = front_matter(SURVEY / "SKILL.md").splitlines()
        events = [line.strip().rstrip(":") for line in lines[lines.index("hooks:") + 1 :] if re.match(r"^  \S", line)]
        self.assertEqual(events, ["Stop"])

    def test_the_stop_hook_runs_the_surveys_own_script(self) -> None:
        command = stop_command()
        self.assertTrue(command.startswith("python3 -I " + STOP_TARGET + " || "), command)
        self.assertTrue((SURVEY / "scripts" / "refs.py").is_file())

    def test_the_stop_hook_blocks_when_its_script_cannot_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / ".claude/skills/paper-survey/scripts"
            scripts.mkdir(parents=True)
            shutil.copy(SURVEY / "scripts" / "refs.py", scripts)  # its modules are missing
            environment = {**os.environ, "CLAUDE_PROJECT_DIR": tmp}
            done = subprocess.run(
                ["bash", "-c", stop_command()], input="{}", capture_output=True, text=True, env=environment
            )

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["decision"], "block")


if __name__ == "__main__":
    unittest.main()
