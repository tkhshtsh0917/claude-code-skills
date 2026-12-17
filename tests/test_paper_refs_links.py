"""The paper survey after the Astra re-check: links appearing later, one paper read twice, and author matches."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import BUNDLES, importable

PAPER_SCRIPTS = BUNDLES / "research" / "skills" / "paper-survey" / "scripts"

importable(PAPER_SCRIPTS)

from refs_lookup import resolve  # noqa: E402
from refs_notes import check, front_matter, note_names  # noqa: E402

RECORD = {"title": ["A Sample Title"], "author": [{"family": "Other"}], "issued": {"date-parts": [[2025]]}}
ACCEPTED = {"found": {"title": "Example title", "authors": ["A One"], "year": 2025}, "score": 95, "status": "confirmed"}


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


class NotesTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.notes = Path(tmp.name).resolve()
        self.state = {"notes_dir": str(self.notes), "survey_note": "s.md"}

    def write(self, name: str, depth: str, body: str = "") -> None:
        note = front_matter(ACCEPTED).replace("TODO: full, abstract or snippet", depth)
        (self.notes / name).write_text(note + body, encoding="utf-8")

    def test_one_paper_read_at_two_depths_is_reported_as_a_conflict(self) -> None:
        results = [dict(ACCEPTED, cited={"read_depth": depth}) for depth in ("snippet", "full")]
        name = str(note_names(results)[0])
        (self.notes / "s.md").write_text(f"[[{name[:-3]}]]", encoding="utf-8")

        for depth in ("snippet", "full"):
            self.write(name, depth)
            problems = check(self.state, results)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("read at different depths (full, snippet)", problems[0])

    def test_unverified_paper_links_with_a_folder_are_reported(self) -> None:
        result = dict(ACCEPTED, cited={"read_depth": "snippet"})
        name = str(note_names([result])[0])
        (self.notes / "s.md").write_text(f"[[{name[:-3]}]]", encoding="utf-8")

        self.write(name, "snippet", "[[papers/2024-other-unverified]]\n")

        self.assertIn("looks like a paper note but was not verified", " ".join(check(self.state, [result])))


class AuthorsTest(unittest.TestCase):
    def lookup(self, authors: list[str]) -> tuple[dict, list[str]]:
        hosts: list[str] = []

        def get(url: str) -> bytes:
            hosts.append(url.split("/")[2])
            return json.dumps({"message": {"items": [RECORD]}}).encode()

        return resolve({"title": "A Sample Title", "year": 2025, "authors": authors}, get), hosts

    def test_authors_that_match_none_do_not_confirm_a_title_match(self) -> None:
        found, hosts = self.lookup(["Alice Different"])

        self.assertEqual(found["status"], "probable")
        self.assertGreater(len(hosts), 1)  # it kept looking

    def test_a_matching_author_confirms_and_no_author_stays_probable(self) -> None:
        self.assertEqual(self.lookup(["B Other"])[0]["status"], "confirmed")
        found, hosts = self.lookup([])
        self.assertEqual((found["status"], len(hosts)), ("probable", 1))


if __name__ == "__main__":
    unittest.main()
