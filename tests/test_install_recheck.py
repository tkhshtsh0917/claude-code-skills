"""Installer cases from the Astra re-check of 2026-12-17: hooked skills held as a whole, names that are one
file, and what git would lose or keep."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import TOOLS, importable

importable(TOOLS)

import install  # noqa: E402
from bundles import Bundle, load  # noqa: E402

HOOKED = "---\nname: demo\nhooks:\n  Stop:\n    - hooks:\n        - command: 'python3 -I \"${CLAUDE_PROJECT_DIR}/.claude/skills/demo/scripts/run.py\"'\n---\n"


def git(repository: Path, *args: str) -> str:
    command = ["git", "-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


class InstallRecheckTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repository = self.root / "repository"
        self.repository.mkdir()
        git(self.repository, "init", "-q")

    def bundle(self, files: dict[str, str], **extra: list[str]) -> Bundle:
        path = self.root / "bundles" / "demo"
        for relative, text in files.items():
            (path / relative).parent.mkdir(parents=True, exist_ok=True)
            (path / relative).write_text(text, encoding="utf-8")
        manifest = {"description": "Demo.", "scopes": ["project", "user"], **extra}
        (path / "bundle.json").write_text(json.dumps(manifest), encoding="utf-8")
        return load(path)

    def put(self, relative: str, text: str) -> Path:
        path = self.repository / ".claude/skills/demo" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_bundle_without_the_script_its_hook_runs_installs_nothing_of_that_skill(self) -> None:
        demo = self.bundle({"skills/demo/SKILL.md": HOOKED, "skills/demo/notes.md": "notes\n"})
        self.put("scripts/run.py", "# the repository's own\n")

        notes = install.install_project(self.repository, [demo], write=True)

        self.assertFalse((self.repository / ".claude/skills/demo/SKILL.md").exists())
        self.assertFalse((self.repository / ".claude/skills/demo/notes.md").exists())
        self.assertIn("the bundle does not ship scripts/run.py, which its hooks run", "\n".join(notes))

    def test_a_file_the_bundle_does_not_ship_holds_a_hooked_skill(self) -> None:
        demo = self.bundle({"skills/demo/SKILL.md": HOOKED, "skills/demo/scripts/run.py": "print()\n"})
        self.put("scripts/helper.py", "# imported by an older run.py\n")

        notes = install.install_project(self.repository, [demo], write=True)

        self.assertFalse((self.repository / ".claude/skills/demo/SKILL.md").exists())
        self.assertIn("scripts/helper.py is not one of the bundle's files", "\n".join(notes))

    def test_a_held_skill_is_neither_updated_nor_pruned(self) -> None:
        demo = self.bundle({"skills/demo/SKILL.md": HOOKED, "skills/demo/scripts/run.py": "print()\n"})
        old = self.put("SKILL.md", "---\nname: demo\nhooks:\n  Stop: []\n---\nold\n")
        legacy = self.put("scripts/legacy.py", "# old dependency\n")
        (self.root / "local.py").write_text("# local\n", encoding="utf-8")
        (self.repository / ".claude/skills/demo/scripts/run.py").symlink_to(self.root / "local.py")
        git(self.repository, "add", "-A")
        git(self.repository, "commit", "-qm", "an older install")

        notes = install.install_project(self.repository, [demo], write=True, upgrade=True)

        self.assertTrue(legacy.exists())
        self.assertIn("\nold\n", old.read_text(encoding="utf-8"))
        self.assertEqual(git(self.repository, "status", "--porcelain"), "")
        self.assertTrue(any(note.startswith("hold ") for note in notes))

    def test_an_extra_name_for_an_installed_file_stops_the_update(self) -> None:
        # A hard link stands in for a name that differs only in case on a file system that ignores case.
        # Its name differs in more than case, so that the link can be made on such a file system too.
        demo = self.bundle({"skills/demo/SKILL.md": "skill\n"})
        install.install_project(self.repository, [demo], write=True)
        skill = self.repository / ".claude/skills/demo"
        os.link(skill / "SKILL.md", skill / "alias.md")
        git(self.repository, "add", "-A")
        git(self.repository, "commit", "-qm", "install")

        with self.assertRaises(SystemExit) as raised:
            install.install_project(self.repository, [demo], write=True, upgrade=True)

        self.assertIn("are the same file here", str(raised.exception))
        self.assertTrue((skill / "SKILL.md").is_file() and (skill / "alias.md").is_file())
        self.assertEqual(len(os.listdir(skill)), 2)
        self.assertEqual(git(self.repository, "status", "--porcelain"), "")

    def test_what_git_would_lose_or_keep_is_reported(self) -> None:
        demo = self.bundle(
            {"skills/demo/SKILL.md": "skill\n", "skills/demo/scripts/run.py": "x\n"}, gitignore=[".demo/"]
        )
        (self.repository / ".gitignore").write_text(".claude/skills/*/scripts/\n", encoding="utf-8")
        (self.repository / ".demo").mkdir()
        (self.repository / ".demo/state.json").write_text("{}", encoding="utf-8")
        git(self.repository, "add", "-f", ".demo/state.json")

        notes = "\n".join(install.install_project(self.repository, [demo], write=True))

        self.assertIn("warning: git ignores .claude/skills/demo/scripts/run.py, so a clone would lack them", notes)
        self.assertIn("warning: git tracks .demo/state.json although it should be ignored", notes)

    def test_a_plain_install_has_no_warnings(self) -> None:
        demo = self.bundle({"skills/demo/SKILL.md": HOOKED, "skills/demo/scripts/run.py": "x\n"}, gitignore=[".demo/"])

        notes = install.install_project(self.repository, [demo], write=True)

        self.assertFalse([note for note in notes if note.startswith(("warning", "hold"))])
        self.assertTrue((self.repository / ".claude/skills/demo/SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
