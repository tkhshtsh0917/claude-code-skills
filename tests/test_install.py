"""The installer must add a bundle's files without replacing or reaching outside what is there."""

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


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repository = self.root / "repository"
        self.repository.mkdir()
        self.demo = self.bundle("demo", gitignore=[".demo/"])

    def bundle(self, name: str, **extra: list[str]) -> Bundle:
        path = self.root / "bundles" / name
        files = {f"skills/{name}/SKILL.md": "skill", f"agents/{name}-agent.md": "agent", f"rules/{name}.md": "rule"}

        for relative, text in files.items():
            (path / relative).parent.mkdir(parents=True, exist_ok=True)
            (path / relative).write_text(text, encoding="utf-8")
        manifest = {"description": "Demo.", "scopes": ["project", "user"], **extra}
        (path / "bundle.json").write_text(json.dumps(manifest), encoding="utf-8")
        return load(path)

    def test_a_preview_writes_nothing(self) -> None:
        notes = install.install_project(self.repository, [self.demo], write=False)

        self.assertEqual(len([note for note in notes if note.startswith("add ")]), 4)
        self.assertEqual(list(self.repository.iterdir()), [])

    def test_a_project_gets_the_files_under_its_claude_folder(self) -> None:
        install.install_project(self.repository, [self.demo], write=True)

        claude = self.repository / ".claude"
        self.assertEqual((claude / "skills/demo/SKILL.md").read_text(encoding="utf-8"), "skill")
        self.assertTrue((claude / "agents/demo-agent.md").is_file())
        self.assertTrue((claude / "rules/demo.md").is_file())
        self.assertFalse((claude / "bundle.json").exists())
        self.assertIn(".demo/", (self.repository / ".gitignore").read_text(encoding="utf-8"))
        self.assertEqual(install.install_project(self.repository, [self.demo], write=True), [])

    def test_an_existing_file_is_kept(self) -> None:
        existing = self.repository / ".claude/rules/demo.md"
        existing.parent.mkdir(parents=True)
        existing.write_text("mine", encoding="utf-8")

        notes = install.install_project(self.repository, [self.demo], write=True)

        self.assertEqual(existing.read_text(encoding="utf-8"), "mine")
        self.assertTrue(any("keep" in note and "rules/demo.md" in note for note in notes))

    def test_a_skill_with_hooks_is_held_when_its_script_is_not_the_bundles(self) -> None:
        skill = self.root / "bundles/demo/skills/demo"
        (skill / "SKILL.md").write_text("---\nname: demo\nhooks:\n  Stop: []\n---\nskill\n", encoding="utf-8")
        (skill / "scripts").mkdir()
        (skill / "scripts/run.py").write_text("print('bundle')\n", encoding="utf-8")
        local = self.root / "local.py"
        local.write_text("# local\n", encoding="utf-8")
        planted = self.repository / ".claude/skills/demo/scripts/run.py"
        planted.parent.mkdir(parents=True)
        planted.symlink_to(local)

        notes = install.install_project(self.repository, [load(self.root / "bundles/demo")], write=True)

        self.assertFalse((self.repository / ".claude/skills/demo/SKILL.md").exists())
        self.assertTrue(any(note.startswith("hold") and "run.py is not the bundle's file" in note for note in notes))
        self.assertTrue((self.repository / ".claude/rules/demo.md").is_file())

    def test_nothing_is_written_through_a_linked_folder(self) -> None:
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.repository / ".claude").mkdir()
        (self.repository / ".claude/skills").symlink_to(elsewhere)

        notes = install.install_project(self.repository, [self.demo], write=True)

        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertTrue(any("link" in note for note in notes))

    def test_gitignore_keeps_its_line_endings_and_gains_each_entry_once(self) -> None:
        ignore = self.repository / ".gitignore"
        ignore.write_bytes(b".venv/\r\n.demo/\r\nold")
        other = self.bundle("other", gitignore=[".demo/", ".other/"])

        install.install_project(self.repository, [self.demo, other], write=True)

        text = ignore.read_bytes()
        self.assertTrue(text.startswith(b".venv/\r\n.demo/\r\nold\r\n"))
        self.assertEqual(text.count(b".demo/"), 1)
        self.assertIn(b".other/\r\n", text)
        self.assertNotIn(b"\n\n", text.replace(b"\r\n", b""))

    def test_a_later_reinclude_is_found_by_asking_git(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.repository)], check=True)
        (self.repository / ".gitignore").write_text(".demo/\n!/.demo/\n", encoding="utf-8")

        notes = install.install_project(self.repository, [self.demo], write=False)

        self.assertTrue(any("git does not ignore .demo/" in note for note in notes))

    def test_a_hard_linked_gitignore_is_left_alone(self) -> None:
        ignore = self.repository / ".gitignore"
        ignore.write_text(".venv/\n", encoding="utf-8")
        os.link(ignore, self.root / "shared-ignore")

        notes = install.install_project(self.repository, [self.demo], write=True)

        self.assertEqual(ignore.read_text(encoding="utf-8"), ".venv/\n")
        self.assertTrue(any("add the lines by hand" in note for note in notes))

    def test_the_user_scope_copies_into_the_claude_folder_itself(self) -> None:
        home = self.root / "home/.claude"
        home.mkdir(parents=True)

        install.install_user(home, [self.demo], write=True)

        self.assertTrue((home / "skills/demo/SKILL.md").is_file())
        self.assertFalse((home / ".gitignore").exists())


class ChoiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.bundles = {"only-project": Bundle("only-project", Path("."), "Demo.", ("project",))}

    def test_a_bundle_is_refused_outside_its_scopes(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            install.choose(["only-project"], "user", self.bundles)

        self.assertIn("not for the user scope", str(raised.exception))

    def test_an_unknown_name_is_refused(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            install.choose(["missing"], "project", self.bundles)

        self.assertIn("unknown bundle", str(raised.exception))

    def test_a_name_given_twice_is_installed_once(self) -> None:
        self.assertEqual(len(install.choose(["only-project"] * 2, "project", self.bundles)), 1)

    def test_the_user_folder_follows_claude_config_dir(self) -> None:
        self.assertEqual(install.user_dir({"CLAUDE_CONFIG_DIR": "/tmp/config"}), Path("/tmp/config"))
        self.assertEqual(install.user_dir({}), Path.home() / ".claude")

    def test_requirements_name_hosts_and_packages(self) -> None:
        needy = Bundle("needy", Path("."), "Demo.", ("project",), hosts=("example.com",), python=("scipy",))

        notes = "\n".join(install.requirements([needy]))

        self.assertIn("example.com", notes)
        self.assertIn("uv add --dev scipy", notes)


if __name__ == "__main__":
    unittest.main()
