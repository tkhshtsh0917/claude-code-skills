"""The paper survey after the Astra re-check: links that appear after the survey started."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import BUNDLES

PAPER_SCRIPTS = BUNDLES / "research" / "skills" / "paper-survey" / "scripts"


def refs(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-I", str(PAPER_SCRIPTS / "refs.py"), *args]
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project))
    return subprocess.run(command, capture_output=True, text=True, env=env, timeout=30)


class LinksTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()

    def test_no_command_writes_or_deletes_through_a_linked_session_folder(self) -> None:
        other = self.project / "other"
        other.mkdir()
        for name in ("candidates.json", "resolved.json"):
            (other / name).write_text("[]", encoding="utf-8")
        (self.project / ".paper-survey").mkdir()
        (self.project / ".paper-survey" / "qa").symlink_to(other)

        for command in ("start", "resolve", "check", "abandon"):
            extra = ("--question", "QA") if command == "start" else ()
            done = refs(self.project, command, "--project", str(self.project), "--session", "qa", *extra)
            self.assertEqual(done.returncode, 1, command)
            self.assertIn("symbolic link", done.stderr)
        self.assertEqual(sorted(p.name for p in other.iterdir()), ["candidates.json", "resolved.json"])

    def test_the_hook_does_not_read_notes_after_a_folder_above_them_became_a_link(self) -> None:
        (self.project / "docs" / "papers").mkdir(parents=True)
        (self.project / "other" / "papers").mkdir(parents=True)
        refs(self.project, "start", "--session", "qa", "--question", "demo")
        (self.project / ".paper-survey" / "qa" / "candidates.json").write_text("[]", encoding="utf-8")
        refs(self.project, "resolve", "--session", "qa", "--pause", "0")
        state = json.loads((self.project / ".paper-survey" / "qa" / "state.json").read_text())
        (self.project / "other" / "papers" / state["survey_note"]).write_text("[[QA-marker]]\n", encoding="utf-8")
        (self.project / "docs").rename(self.project / "originals")
        (self.project / "docs").symlink_to(self.project / "other")

        done = subprocess.run(
            [sys.executable, "-I", str(PAPER_SCRIPTS / "refs.py"), "stop-hook"], input='{"session_id": "qa"}',
            capture_output=True, text=True, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project)), timeout=30,
        )  # fmt: skip

        reason = json.loads(done.stdout)["reason"]
        self.assertIn("has become a symbolic link", reason)
        self.assertNotIn("QA-marker", reason)


if __name__ == "__main__":
    unittest.main()
