"""install.py --update must refresh a bundle's skills and agents, keep its rules, and stay undoable."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import TOOLS, importable

importable(TOOLS)

import install  # noqa: E402
from bundles import load  # noqa: E402


def write_tree(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def git(repository: Path, *args: str) -> str:
    command = ["git", "-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


class UpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bundle = self.root / "bundles" / "demo"
        write_tree(bundle, {
            "skills/demo/SKILL.md": "new skill\n",
            "skills/demo/scripts/run.py": "new script\n",
            "agents/demo-agent.md": "new agent\n",
            "rules/demo.md": "new rules\n",
            "bundle.json": json.dumps({"description": "Demo.", "scopes": ["project", "user"],
                                       "retired": ["skills/old-demo"]}),
        })  # fmt: skip
        self.demo = load(bundle)
        self.old = {
            "skills/demo/SKILL.md": "old skill\n",
            "skills/demo/scripts/gone.py": "old script\n",
            "agents/demo-agent.md": "old agent\n",
            "rules/demo.md": "our trimmed rules\n",
            "skills/old-demo/SKILL.md": "a skill the bundle dropped\n",
            "skills/ours/SKILL.md": "a skill of our own\n",
        }

    def project(self) -> Path:
        repository = self.root / "repository"
        write_tree(repository / ".claude", self.old)
        git(repository, "init", "-q")
        git(repository, "add", "-A")
        git(repository, "commit", "-qm", "install an old version")
        return repository

    def assert_updated(self, claude: Path) -> None:
        self.assertEqual((claude / "skills/demo/SKILL.md").read_text(encoding="utf-8"), "new skill\n")
        self.assertEqual((claude / "skills/demo/scripts/run.py").read_text(encoding="utf-8"), "new script\n")
        self.assertFalse((claude / "skills/demo/scripts/gone.py").exists())
        self.assertEqual((claude / "agents/demo-agent.md").read_text(encoding="utf-8"), "new agent\n")
        self.assertEqual((claude / "rules/demo.md").read_text(encoding="utf-8"), "our trimmed rules\n")
        self.assertTrue((claude / "skills/old-demo/SKILL.md").exists())
        self.assertTrue((claude / "skills/ours/SKILL.md").exists())

    def test_a_project_gets_this_version_of_skills_and_agents_but_keeps_its_rules(self) -> None:
        repository = self.project()

        notes = "\n".join(install.install_project(repository, [self.demo], write=True, upgrade=True))

        self.assert_updated(repository / ".claude")
        self.assertIn("dropped from the demo bundle", notes)
        self.assertIn("rules/demo.md (differs", notes)

    def test_without_update_nothing_that_exists_changes(self) -> None:
        repository = self.project()

        install.install_project(repository, [self.demo], write=True)

        self.assertEqual(git(repository, "status", "--porcelain"), "?? .claude/skills/demo/scripts/run.py\n")

    def test_uncommitted_changes_stop_a_project_update(self) -> None:
        repository = self.project()
        (repository / ".claude/agents/demo-agent.md").write_text("local fix\n", encoding="utf-8")

        with self.assertRaises(SystemExit) as raised:
            install.install_project(repository, [self.demo], write=True, upgrade=True)

        self.assertIn("uncommitted", str(raised.exception))
        self.assertEqual((repository / ".claude/agents/demo-agent.md").read_text(encoding="utf-8"), "local fix\n")

    def test_the_user_folder_is_backed_up_before_it_changes(self) -> None:
        claude = self.root / "home" / ".claude"
        write_tree(claude, self.old)

        notes = install.install_user(claude, [self.demo], write=True, upgrade=True)

        self.assert_updated(claude)
        backup = Path(next(note for note in notes if note.startswith("backup: "))[len("backup: ") :])
        self.assertEqual(backup.parent, claude.parent)
        self.assertEqual((backup / "skills/demo/SKILL.md").read_text(encoding="utf-8"), "old skill\n")
        self.assertEqual((backup / "skills/demo/scripts/gone.py").read_text(encoding="utf-8"), "old script\n")


if __name__ == "__main__":
    unittest.main()
