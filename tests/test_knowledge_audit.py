"""The vault audit must find broken links, orphans and front matter problems without reading hidden folders."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import BUNDLES, importable

KNOWLEDGE_SCRIPTS = BUNDLES / "knowledge" / "skills" / "knowledge-maintenance" / "scripts"

importable(KNOWLEDGE_SCRIPTS)

from knowledge_audit import audit, split_front_matter  # noqa: E402

NOTES = {
    "index.md": "---\ntags: [home]\n---\nSee [[Alpha]], [[projects/beta|Beta]], ![[diagram.png]] and [[#Top]].\n",
    "Alpha.md": "---\ntags: [a]\n---\nBack to [[index]]. Broken: [[Gamma]]. Code `[[NotALink]]`.\n",
    "projects/beta.md": "No front matter, links to [[alpha#Section]].\n",
    "lonely.md": "---\ntags: [x]\n---\nNobody links here.\n",
    "empty.md": "---\ntags: [x]\n---\n\n",
    "broken-meta.md": "---\ntags: [x]\nNo closing line.\n",
    "archive/Alpha.md": "---\ntags: [old]\n---\nAn older alpha.\n",
    ".obsidian/plugins/x/data.json": '{"token": "must not be read"}',
    "diagram.png": "",
}


class AuditTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        for name, text in NOTES.items():
            path = self.vault / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.report = audit(self.vault, ["tags"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_only_missing_targets_are_broken(self) -> None:
        self.assertEqual([b["target"] for b in self.report["broken_links"]], ["Gamma"])

    def test_orphans_ambiguous_and_empty(self) -> None:
        self.assertIn("lonely.md", self.report["orphans"])
        self.assertNotIn("Alpha.md", self.report["orphans"])
        self.assertEqual(sorted(self.report["ambiguous_names"]["alpha"]), ["Alpha.md", "archive/Alpha.md"])
        self.assertIn("empty.md", self.report["empty"])

    def test_front_matter_problems(self) -> None:
        problems = {(f["note"], f["problem"]) for f in self.report["front_matter"]}
        self.assertIn(("broken-meta.md", "unterminated front matter"), problems)
        self.assertIn(("broken-meta.md", "missing tags"), problems)
        self.assertIn(("projects/beta.md", "missing tags"), problems)
        self.assertEqual(len(problems), 3)

    def test_unterminated_front_matter_is_detected(self) -> None:
        self.assertEqual(split_front_matter("---\nkey: 1\nbody")[::2], ("", False))
        self.assertIsNone(split_front_matter("plain text")[0])

    def test_hidden_folders_are_not_counted(self) -> None:
        self.assertEqual(self.report["notes"], 7)

    def test_links_are_credited_to_the_note_they_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            notes = {
                "A/Index.md": "a",
                "B/Index.md": "b",
                "hub.md": "[[A/Index]] and [guide](docs/Guide%20One.md) and [site](https://example.com/x.md)",
                "docs/Guide One.md": "[back](../hub.md) [gone](missing.md)",
            }
            for name, text in notes.items():
                (vault / name).parent.mkdir(parents=True, exist_ok=True)
                (vault / name).write_text(text, encoding="utf-8")
            report = audit(vault, [])

            self.assertEqual(report["orphans"], ["B/Index.md"])
            self.assertEqual([b["target"] for b in report["broken_links"]], ["missing.md"])

    def test_files_behind_symbolic_links_are_not_read(self) -> None:
        secret = self.vault / ".obsidian" / "secret.md"
        secret.write_text("[[Leaked Target]]", encoding="utf-8")
        (self.vault / "visible.md").symlink_to(secret)
        (self.vault / "linked-folder").symlink_to(self.vault / ".obsidian", target_is_directory=True)
        report = audit(self.vault, ["tags"])

        self.assertEqual(report["notes"], 7)
        self.assertNotIn("Leaked Target", str(report))

    def test_parentheses_in_a_link_destination_are_kept(self) -> None:
        (self.vault / "NLP(2025).md").write_text("text\n", encoding="utf-8")
        (self.vault / "Paren.md").write_text("[paper](NLP(2025).md)\n", encoding="utf-8")
        report = audit(self.vault, [])
        self.assertNotIn("NLP(2025", [b["target"] for b in report["broken_links"]])
        self.assertNotIn("NLP(2025).md", report["orphans"])

    def test_refuses_a_folder_that_is_not_a_vault(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            command = [sys.executable, "-I", str(KNOWLEDGE_SCRIPTS / "knowledge_audit.py"), tmp]
            done = subprocess.run(command, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("no .obsidian folder", done.stderr)


class RecheckTest(unittest.TestCase):
    """Cases from the Astra re-check of 2026-12-17 (N8, N9)."""

    def test_bracketed_links_with_spaces_and_empty_front_matter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            (vault / "Home.md").write_text("[go](<Paper Notes.md>)\n[bad](<No Such.md>)\n", encoding="utf-8")
            (vault / "Paper Notes.md").write_text("Body\n", encoding="utf-8")
            (vault / "only.md").write_text("---\n---\n", encoding="utf-8")
            (vault / "rule.md").write_text("---\ntitle: Test\n---\n- - -\n", encoding="utf-8")

            report = audit(vault, [])

        self.assertEqual(report["broken_links"], [{"note": "Home.md", "target": "No Such.md", "embed": False}])
        self.assertNotIn("Paper Notes.md", report["orphans"])
        self.assertEqual(report["front_matter"], [])
        self.assertEqual(report["empty"], ["only.md"])
        self.assertEqual(split_front_matter("---\n---\nbody\n"), ("", "body\n", True))


if __name__ == "__main__":
    unittest.main()
