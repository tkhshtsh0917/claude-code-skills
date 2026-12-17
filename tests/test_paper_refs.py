"""Reference verification for the paper-survey skill: scoring, lookups and the completeness check."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable

from tests.support import BUNDLES, importable

PAPER_SCRIPTS = BUNDLES / "research" / "skills" / "paper-survey" / "scripts"

importable(PAPER_SCRIPTS)

from refs_lookup import normalize_arxiv, normalize_doi, resolve  # noqa: E402
from refs_match import score, title_similarity  # noqa: E402
from refs_notes import check, front_matter, listed_title, note_name, note_names, parse_front_matter, save_json  # noqa: E402

PAPER = {
    "title": "Steering Semantic Data Processing With DocWrangler",
    "authors": ["Shreya Shankar", "Bhavya Chopra", "Eugene Wu"],
    "year": 2025,
}
ATOM = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2504.14764v1</id><published>2025-04-20T00:00:00Z</published>
<title>{PAPER["title"]}</title>
<author><name>Shreya Shankar</name></author><author><name>Bhavya Chopra</name></author>
</entry></feed>""".encode()


def fake_get(routes: dict[str, bytes]) -> Callable[[str], bytes]:
    def get(url: str) -> bytes:
        for prefix, body in routes.items():
            if url.startswith(prefix):
                return body
        raise OSError(f"offline: {url}")

    return get


class MatchTest(unittest.TestCase):
    def test_same_paper_scores_as_confirmed(self) -> None:
        found = dict(PAPER, authors=["Shankar, Shreya", "Chopra, Bhavya"])
        self.assertGreaterEqual(score(PAPER, found), 80)

    def test_different_paper_scores_low(self) -> None:
        other = {"title": "Attention Is All You Need", "authors": ["Ashish Vaswani"], "year": 2017}
        self.assertLess(score(PAPER, other), 65)

    def test_titles_without_spaces_use_character_bigrams(self) -> None:
        self.assertEqual(title_similarity("日本語の文書検索", "日本語の文書検索"), 1.0)
        self.assertLess(title_similarity("日本語の文書検索", "英語の画像生成"), 0.5)

    def test_identifiers_are_normalized(self) -> None:
        self.assertEqual(normalize_arxiv("arXiv:2504.14764v2"), "2504.14764")
        self.assertEqual(normalize_arxiv("not an id"), "")
        self.assertEqual(normalize_doi("https://doi.org/10.1145/3746059.3747625"), "10.1145/3746059.3747625")


class ResolveTest(unittest.TestCase):
    def test_arxiv_id_is_confirmed_with_the_database_record(self) -> None:
        cited = dict(PAPER, arxiv_id="2504.14764v1", title="Steering semantic data processing with DocWrangler")
        result = resolve(cited, fake_get({"https://export.arxiv.org/": ATOM}))
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["found"]["title"], PAPER["title"])
        self.assertEqual(result["found"]["arxiv_id"], "2504.14764")

    def test_wrong_identifier_falls_back_to_title_search(self) -> None:
        crossref = {"message": {"items": [{"title": [PAPER["title"]], "DOI": "10.1145/3746059.3747625",
                                           "author": [{"family": "Shankar", "given": "Shreya"}],
                                           "issued": {"date-parts": [[2025, 9]]}}]}}  # fmt: skip
        routes = {"https://api.crossref.org/works?": json.dumps(crossref).encode()}
        result = resolve(dict(PAPER, doi="10.9999/made-up"), fake_get(routes))
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["found"]["doi"], "10.1145/3746059.3747625")
        self.assertTrue(any("crossref:" in error for error in result["errors"]))

    def test_a_title_match_without_authors_is_only_probable(self) -> None:
        # Another work with the same title would score as high, so title and year alone do not confirm.
        crossref = {"message": {"items": [{"title": [PAPER["title"]], "DOI": "10.1145/3746059.3747625",
                                           "author": [{"family": "Shankar", "given": "Shreya"}],
                                           "issued": {"date-parts": [[2025, 9]]}}]}}  # fmt: skip
        routes = {"https://api.crossref.org/works?": json.dumps(crossref).encode()}
        anonymous = {"title": PAPER["title"], "year": 2025}

        self.assertEqual(resolve(anonymous, fake_get(routes))["status"], "probable")
        self.assertEqual(resolve(dict(anonymous, authors=PAPER["authors"]), fake_get(routes))["status"], "confirmed")

    def test_an_identifier_confirms_without_authors(self) -> None:
        cited = {"title": PAPER["title"], "year": 2025, "arxiv_id": "2504.14764"}

        self.assertEqual(resolve(cited, fake_get({"https://export.arxiv.org/": ATOM}))["status"], "confirmed")

    def test_missing_or_mistyped_fields_do_not_crash(self) -> None:
        cited = {"title": None, "authors": [None, "Shreya Shankar"], "year": "2025", "arxiv_id": "2504.14764"}
        result = resolve(cited, fake_get({"https://export.arxiv.org/": ATOM}))
        self.assertIn(result["status"], ("probable", "not_found"))
        self.assertEqual(score({"title": None}, {"title": None}), 20)  # only the neutral author and year parts

    def test_identifiers_of_the_wrong_type_are_ignored(self) -> None:
        result = resolve({"doi": 42, "arxiv_id": ["x"], "title": 7}, fake_get({}))
        self.assertEqual((result["status"], result["errors"]), ("not_found", []))

    def test_fabricated_reference_is_not_found(self) -> None:
        empty = {
            "https://api.crossref.org/": b'{"message": {"items": []}}',
            "https://api.openalex.org/": b'{"results": []}',
            "https://api.semanticscholar.org/": b'{"data": []}',
        }
        result = resolve({"title": "A Paper That Does Not Exist At All", "year": 2026}, fake_get(empty))
        self.assertEqual((result["status"], result["found"]), ("not_found", None))


class ListingTest(unittest.TestCase):
    def test_a_rejected_candidate_is_listed_under_its_own_title(self) -> None:
        # Its closest record is another work; naming that one would mislead.
        rejected = {"cited": {"title": "A pull request"}, "found": {"title": "Another paper"}, "status": "not_found"}
        accepted = {**rejected, "status": "confirmed"}

        self.assertEqual(listed_title(rejected), "A pull request")
        self.assertEqual(listed_title(accepted), "Another paper")
        self.assertEqual(listed_title({"cited": {}, "found": None, "status": "not_found"}), "(no title)")


class CheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.notes = Path(self.tmp.name).resolve()  # refs.py start stores the real path
        self.result = resolve(dict(PAPER, arxiv_id="2504.14764"), fake_get({"https://export.arxiv.org/": ATOM}))
        self.state = {"notes_dir": str(self.notes), "survey_note": "survey.md"}
        self.note = self.notes / note_name(self.result["found"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_complete_survey(self) -> None:
        meta = front_matter(self.result).replace('"TODO: full, abstract or snippet"', '"full"')
        self.note.write_text(meta + "# Notes\nThe IDE has three features (Section 4).\n", encoding="utf-8")
        (self.notes / "survey.md").write_text(f"- [[{self.note.stem}]] arXiv 2504.14764\n", encoding="utf-8")

    def test_front_matter_round_trips(self) -> None:
        meta = parse_front_matter(front_matter(self.result))
        self.assertEqual((meta["title"], meta["arxiv_id"], meta["status"]), (PAPER["title"], "2504.14764", "confirmed"))

    def test_complete_survey_passes(self) -> None:
        self.write_complete_survey()
        self.assertEqual(check(self.state, [self.result]), [])

    def test_missing_note_and_survey_are_reported(self) -> None:
        problems = check(self.state, [self.result])
        self.assertTrue(any("missing note" in p for p in problems))
        self.assertTrue(any("missing survey note" in p for p in problems))

    def test_edited_title_todo_and_unverified_identifier_are_reported(self) -> None:
        self.write_complete_survey()
        text = self.note.read_text(encoding="utf-8").replace("DocWrangler", "DocWrangler 2")
        self.note.write_text(text + "TODO results\nSee arXiv 2401.00001.\n", encoding="utf-8")
        problems = " | ".join(check(self.state, [self.result]))
        for expected in ("title differs", "TODO left", "unverified identifier 2401.00001"):
            self.assertIn(expected, problems)

    def test_different_papers_with_the_same_base_name_get_distinct_notes(self) -> None:
        title = "Dense Retrieval for Japanese Search Systems at Scale"
        base: dict[str, Any] = {"title": title, "authors": ["Taro Sato"], "year": 2025, "doi": ""}
        first: dict[str, Any] = {"status": "confirmed", "found": dict(base, arxiv_id="2501.00001")}
        second: dict[str, Any] = {
            "status": "confirmed",
            "found": dict(base, title=title + " II", arxiv_id="2502.00002"),
        }
        again: dict[str, Any] = {"status": "probable", "found": dict(base, arxiv_id="2501.00001")}
        names = note_names([first, second, {"status": "not_found", "found": None}, again])
        self.assertEqual(names[2], None)
        self.assertEqual(names[0], names[3])
        self.assertNotEqual(names[0], names[1])
        self.assertTrue(str(names[1]).endswith("-2502-00002.md"))

    def test_many_papers_with_the_same_base_name_and_identifier_prefix_stay_distinct(self) -> None:
        prefix = "10.1000/a.b.c.d.e.f.g.h"  # longer than the part of the identifier used in the name
        base: dict[str, Any] = {"title": "Same Title", "authors": ["Taro Sato"], "year": 2025, "arxiv_id": ""}
        results = [{"status": "confirmed", "found": dict(base, doi=f"{prefix}.{n}")} for n in range(4)]
        names = note_names(results)
        self.assertEqual(len(set(names)), 4)

    def test_survey_link_without_note_is_reported(self) -> None:
        self.write_complete_survey()
        (self.notes / "survey.md").write_text(
            f"[[{self.note.stem}]] [[2025-ghost-paper]] [[glossary]]\n", encoding="utf-8"
        )
        problems = " | ".join(check(self.state, [self.result]))
        self.assertIn("[[2025-ghost-paper]] looks like a paper note but was not verified", problems)
        self.assertIn("link [[glossary]] has no note", problems)

    def test_a_paper_note_must_keep_the_scouts_reading_depth_and_link_only_verified_papers(self) -> None:
        self.write_complete_survey()
        self.result["cited"] = {**self.result.get("cited", {}), "read_depth": "snippet"}
        self.note.write_text(self.note.read_text(encoding="utf-8") + "See [[2024-other-unverified]].\n")
        problems = " | ".join(check(self.state, [self.result]))
        self.assertIn("read_depth is full, but the scout read snippet", problems)
        self.assertIn("[[2024-other-unverified]] looks like a paper note but was not verified", problems)

    def test_survey_must_link_every_verified_paper(self) -> None:
        self.write_complete_survey()
        (self.notes / "survey.md").write_text("", encoding="utf-8")
        self.assertIn("no link to the verified paper note", " ".join(check(self.state, [self.result])))

    def test_edited_authors_year_or_score_are_reported(self) -> None:
        self.write_complete_survey()
        text = self.note.read_text(encoding="utf-8")
        text = text.replace("year: 2025", "year: 2019").replace('"Shreya Shankar"', '"Someone Else"')
        self.note.write_text(text.replace("match_score: ", "match_score: 1"), encoding="utf-8")
        problems = " | ".join(check(self.state, [self.result]))
        for key in ("authors", "year", "match_score"):
            self.assertIn(f"{key} differs from the database record", problems)


class StopHookTest(unittest.TestCase):
    def run_hook(self, project: Path, session: str) -> str:
        command = [sys.executable, "-I", str(PAPER_SCRIPTS / "refs.py"), "stop-hook"]
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project))
        event = json.dumps({"session_id": session, "cwd": str(project)})
        done = subprocess.run(command, input=event, capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_without_a_survey_the_hook_stays_silent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_hook(Path(tmp), "abc-123"), "")

    def run_refs(self, project: Path, *args: str) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            "-I",
            str(PAPER_SCRIPTS / "refs.py"),
            *args,
            "--project",
            str(project),
            "--session",
            "s1",
        ]
        return subprocess.run(command, capture_output=True, text=True, timeout=30)

    def test_a_new_survey_does_not_inherit_the_previous_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self.run_refs(project, "start", "--question", "first", "--notes-dir", "notes")
            state = project / ".paper-survey" / "s1" / "state.json"
            save_json(state, dict(json.loads(state.read_text()), status="complete"))
            save_json(state.with_name("resolved.json"), [])
            started = self.run_refs(project, "start", "--question", "second", "--notes-dir", "notes")
            survey = [line.split(": ", 1)[1] for line in started.stdout.splitlines() if line.startswith("survey note")][
                0
            ]
            (project / "notes").mkdir()
            (project / "notes" / survey).write_text("", encoding="utf-8")

            checked = self.run_refs(project, "check")
            self.assertEqual(checked.returncode, 1)
            self.assertIn("not resolved yet", checked.stdout)

    def test_a_passed_survey_is_checked_again_at_the_next_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            state = project / ".paper-survey" / "abc-123" / "state.json"
            save_json(state, {"notes_dir": str(project), "survey_note": "survey.md", "status": "complete"})
            save_json(state.with_name("resolved.json"), [])
            (project / "survey.md").write_text("fine\n", encoding="utf-8")
            self.assertEqual(self.run_hook(project, "abc-123"), "")

            (project / "survey.md").write_text("see arXiv 2401.00001\n", encoding="utf-8")
            self.assertEqual(json.loads(self.run_hook(project, "abc-123"))["decision"], "block")
            self.assertEqual(json.loads(state.read_text())["status"], "complete")  # the hook writes nothing

    def test_the_hook_neither_writes_nor_reads_through_planted_links(self) -> None:
        # The hook runs outside the sandbox; a sandboxed command could plant these links.
        with tempfile.TemporaryDirectory() as tmp:
            project, victim = Path(tmp).resolve() / "project", Path(tmp) / "settings.json"
            victim.write_text("{}", encoding="utf-8")
            session = project / ".paper-survey" / "s1"
            crafted = {"hooks": {"x": 1}, "notes_dir": str(project), "survey_note": "s.md", "status": "complete"}
            save_json(session / "state.json", crafted)
            (project / "new.md").write_text("a note\n", encoding="utf-8")
            (session / "state.json.tmp").symlink_to(victim)
            self.assertEqual(json.loads(self.run_hook(project, "s1"))["decision"], "block")
            self.assertEqual(victim.read_text(encoding="utf-8"), "{}")

            (session / "state.json").unlink()
            (session / "state.json").symlink_to(victim)
            self.assertIn("symbolic link", json.loads(self.run_hook(project, "s1"))["reason"])
            self.assertEqual(victim.read_text(encoding="utf-8"), "{}")

    def test_the_hook_does_not_read_notes_through_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, elsewhere = Path(tmp).resolve() / "project", Path(tmp) / "private.md"
            elsewhere.write_text("[[QA-sentinel]]\n", encoding="utf-8")
            state = project / ".paper-survey" / "s1" / "state.json"
            save_json(state, {"notes_dir": str(project), "survey_note": "survey.md", "status": "complete"})
            save_json(state.with_name("resolved.json"), [])
            (project / "survey.md").symlink_to(elsewhere)

            reason = json.loads(self.run_hook(project, "s1"))["reason"]

            self.assertIn("symbolic link", reason)
            self.assertNotIn("QA-sentinel", reason)

    def test_saving_replaces_a_link_instead_of_writing_through_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            victim, path = Path(tmp) / "victim.json", Path(tmp) / "state.json"
            victim.write_text("{}", encoding="utf-8")
            path.symlink_to(victim)

            save_json(path, {"status": "open"})

            self.assertEqual(victim.read_text(encoding="utf-8"), "{}")
            self.assertFalse(path.is_symlink())

    def test_damaged_state_blocks_and_can_still_be_abandoned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = project / ".paper-survey" / "s1" / "state.json"
            state.parent.mkdir(parents=True)
            state.write_text('{"status": "op', encoding="utf-8")
            self.assertEqual(json.loads(self.run_hook(project, "s1"))["decision"], "block")

            self.assertEqual(self.run_refs(project, "abandon").returncode, 0)
            self.assertEqual(self.run_hook(project, "s1"), "")

    def test_unresolved_survey_waits_until_a_paper_or_survey_note_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            notes = project / "notes"
            notes.mkdir()
            (notes / "2020-old-note.md").write_text("from an earlier survey\n", encoding="utf-8")
            (notes / "dangling.md").symlink_to(project / "missing.md")
            self.assertEqual(self.run_refs(project, "start", "--question", "q", "--notes-dir", "notes").returncode, 0)
            self.assertEqual(self.run_hook(project, "s1"), "")

            (notes / "2020-old-note.md").touch()  # existing paper notes count only when they change
            os.utime(notes / "2020-old-note.md", (1, 1))
            self.assertIn("not resolved yet", json.loads(self.run_hook(project, "s1"))["reason"])

    def test_a_new_note_counts_whatever_its_name_or_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            notes = project / "notes"
            (notes / ".obsidian").mkdir(parents=True)
            (notes / "my-own-note.md").write_text("an existing note\n", encoding="utf-8")
            self.run_refs(project, "start", "--question", "q", "--notes-dir", "notes")

            (notes / "my-own-note.md").write_text("an unrelated edit in the vault\n", encoding="utf-8")
            (notes / ".obsidian" / "workspace.md").write_text("app state\n", encoding="utf-8")
            self.assertEqual(self.run_hook(project, "s1"), "")

            (notes / "papers").mkdir()
            (notes / "papers" / "a-paper.md").write_text("unverified\n", encoding="utf-8")
            self.assertIn("not resolved yet", json.loads(self.run_hook(project, "s1"))["reason"])

    def test_an_open_survey_cannot_be_restarted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self.assertEqual(self.run_refs(project, "start", "--question", "q", "--notes-dir", "notes").returncode, 0)
            again = self.run_refs(project, "start", "--question", "q", "--notes-dir", "notes")
            self.assertEqual(again.returncode, 1)
            self.assertIn("still open", again.stderr)

    def test_a_question_without_ascii_words_gets_a_distinct_survey_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            started = self.run_refs(Path(tmp), "start", "--question", "負例の補正", "--notes-dir", "notes")
            self.assertRegex(started.stdout, r"survey note: survey-\d{8}-\d{6}\.md")

    def test_open_incomplete_survey_blocks_and_abandoned_does_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".paper-survey" / "abc-123" / "state.json"
            save_json(state, {"notes_dir": tmp, "survey_note": "survey.md", "status": "open"})
            save_json(state.with_name("resolved.json"), [])
            self.assertEqual(json.loads(self.run_hook(Path(tmp), "abc-123"))["decision"], "block")

            save_json(state, {"notes_dir": tmp, "survey_note": "survey.md", "status": "abandoned"})
            self.assertEqual(self.run_hook(Path(tmp), "abc-123"), "")


if __name__ == "__main__":
    unittest.main()
