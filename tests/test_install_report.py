"""What install.py says at the end: "run again with --write" only when --write would write something."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import TOOLS


def install(*options: object, home: Path) -> str:
    command = [sys.executable, "-I", str(TOOLS / "install.py"), *map(str, options)]
    env = dict(os.environ, HOME=str(home), CLAUDE_CONFIG_DIR=str(home / ".claude"))
    return subprocess.run(command, capture_output=True, text=True, check=True, timeout=60, env=env).stdout


def git(repository: Path, *args: str) -> str:
    command = ["git", "-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


class ReportTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")

    def test_the_last_line_follows_what_would_be_written(self) -> None:
        preview = install("--project", self.repo, "ml", home=self.home)
        untouched = not (self.repo / ".claude").exists()
        install("--project", self.repo, "ml", "--write", home=self.home)
        again = install("--project", self.repo, "ml", "--write", home=self.home)

        self.assertTrue(preview.rstrip().endswith("run again with --write to apply"))
        self.assertTrue(untouched)
        self.assertEqual(again, "nothing to change\n")

    def test_a_kept_file_alone_is_nothing_to_apply(self) -> None:
        install("--project", self.repo, "ml", "--write", home=self.home)
        rules = self.repo / ".claude/rules/ml.md"
        rules.write_text(rules.read_text(encoding="utf-8") + "ours\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "install")

        for options in ((), ("--write",), ("--update",), ("--update", "--write")):
            with self.subTest(options=options):
                said = install("--project", self.repo, "ml", *options, home=self.home)
                self.assertIn("keep ", said.splitlines()[0])  # the difference is still pointed out
                self.assertTrue(said.rstrip().endswith("nothing to change"), said)
                self.assertNotIn("run again", said)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_the_user_scope_reports_the_same_way(self) -> None:
        preview = install("--user", "ml", home=self.home)
        install("--user", "ml", "--write", home=self.home)
        again = install("--user", "ml", "--write", home=self.home)

        self.assertTrue(preview.rstrip().endswith("run again with --write to apply"))
        self.assertEqual(again, "nothing to change\n")


if __name__ == "__main__":
    unittest.main()
