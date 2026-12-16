"""``compare_runs.py`` from the command line: the three modes and what each may show."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.evaluation_suite import QUERIES, make_suite, run_script, write_run
from tests.support import EVALUATION_SCRIPTS, importable

try:
    import ir_measures  # noqa: F401
    import scipy  # noqa: F401
except ImportError as missing:
    raise unittest.SkipTest(
        "needs ir_measures and scipy (check.sh runs these tests in the tool environment)"
    ) from missing

importable(EVALUATION_SCRIPTS)

from compare_runs import decide  # noqa: E402


class Suite:
    """``dense`` beats ``bm25`` on eleven queries and leaves the twelfth unanswered; ``same`` equals ``bm25``."""

    def __init__(self, root: Path) -> None:
        self.path = make_suite(root)
        self.holdout = root / "holdout"
        weak = {query: "bad" for query in QUERIES}
        strong = {query: "good" for query in QUERIES[:11]}
        self.runs = [
            write_run(root / f"{name}.run", ranks)
            for name, ranks in [("bm25", weak), ("dense", strong), ("same", weak)]
        ]

    def compare(self, *options: object) -> tuple[int, str]:
        result = run_script("compare_runs.py", self.path, *self.runs, *options)
        return result.returncode, result.stdout + result.stderr


class CompareRunsTest(unittest.TestCase):
    def test_unlocked_results_are_exploratory_and_show_the_losses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, report = Suite(Path(tmp)).compare()

        self.assertEqual(code, 0, report)
        self.assertIn("Mode: exploratory: the protocol is not locked", report)
        self.assertIn("12 queries (0 without a document nDCG@10 counts as relevant)", report)
        self.assertRegex(report, r"\| dense \| \+0\.2857 .* 0\.0063 \| 0\.0127 \| 11 / 1 / 0 \| better \|")
        self.assertRegex(report, r"\| same \| \+0\.0000 .* 0 / 0 / 12 \| no decision \|")
        self.assertIn("- dense: q12 (-0.631)", report)
        self.assertIn("| dense | 0.9167 | 0.9167 | 0.9167 | 1 |", report)

    def test_locked_results_are_development_until_a_file_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            run_script("protocol.py", "lock", suite.path)
            self.assertIn("Mode: development: protocol locked at", suite.compare()[1])

            (suite.path / "dev.qrels").write_text("q1 0 good-q1 1\nq2 0 good-q2 1\n", encoding="utf-8")
            self.assertIn("Mode: exploratory: changed since the lock: dev.qrels", suite.compare()[1])

    def test_confirm_needs_an_intact_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            code, report = suite.compare("--confirm")
            self.assertEqual(code, 1)
            self.assertIn("--confirm needs a confirm split and an intact lock", report)

            run_script("protocol.py", "lock", suite.path)
            (suite.holdout / "confirm.qrels").write_text("q1 0 good-q1 1\nq2 0 good-q2 1\n", encoding="utf-8")
            self.assertEqual(suite.compare("--confirm")[0], 1)
            self.assertFalse((suite.holdout / "confirm-runs.jsonl").exists())

    def test_confirm_runs_are_counted_and_show_no_per_query_detail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            run_script("protocol.py", "lock", suite.path)
            numbers = Path(tmp) / "numbers.json"
            code, first = suite.compare("--confirm", "--json", numbers)
            second = suite.compare("--confirm")[1]
            written = json.loads(numbers.read_text(encoding="utf-8"))
            log = (suite.holdout / "confirm-runs.jsonl").read_text(encoding="utf-8").splitlines()

        self.assertEqual(code, 0, first)
        self.assertIn("Mode: CONFIRMATION run 1,", first)
        self.assertNotIn("Largest losses", first)
        self.assertIn("CONFIRMATION run 2,", second)
        self.assertIn("used before under this lock", second)
        self.assertEqual(len(log), 2)
        self.assertEqual(sorted(json.loads(log[0])["runs"]), ["bm25", "dense", "same"])
        self.assertEqual(written["comparisons"]["dense"]["decision"], "better")
        self.assertEqual(written["qrels"]["queries"], 12)
        self.assertEqual(written["systems"]["dense"]["not_answered"], 1)
        self.assertEqual(written["warnings"], [])
        self.assertNotIn("q12", json.dumps(written))

    def test_claude_code_can_compare_on_dev_but_not_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            run_script("protocol.py", "lock", suite.path)
            refused = run_script("compare_runs.py", suite.path, *suite.runs, "--confirm", inside_claude_code=True)
            allowed = run_script("compare_runs.py", suite.path, *suite.runs, inside_claude_code=True)

            self.assertEqual(refused.returncode, 1)
            self.assertIn("your own terminal, outside Claude Code", refused.stderr)
            self.assertFalse((suite.holdout / "confirm-runs.jsonl").exists())
            self.assertIn("Mode: development", allowed.stdout)

    def test_bad_input_stops_with_a_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            missing = run_script("compare_runs.py", suite.path, suite.runs[0], Path(tmp) / "none.run")
            alone = run_script("compare_runs.py", suite.path, suite.runs[1])
            (suite.path / "protocol.json").write_text(json.dumps({"primary": "nDCG@10"}), encoding="utf-8")
            broken = suite.compare()

        self.assertIn("run files must exist", missing.stderr)
        self.assertIn("give the baseline run (bm25)", alone.stderr)
        self.assertIn("protocol.json:", broken[1])
        self.assertEqual((missing.returncode, alone.returncode, broken[0]), (1, 1, 1))

    def test_decision_needs_significance_and_a_difference_that_matters(self) -> None:
        protocol = {"alpha": 0.05, "min_effect": 0.01}
        self.assertEqual(decide(0.02, 0.01, protocol), "better")
        self.assertEqual(decide(-0.02, 0.01, protocol), "worse")
        self.assertEqual(decide(0.02, 0.05, protocol), "no decision")
        self.assertEqual(decide(0.005, 0.001, protocol), "no decision")
        self.assertEqual(decide(float("nan"), 0.001, protocol), "no decision")
        self.assertEqual(decide(0.02, float("nan"), protocol), "no decision")

    def test_two_names_for_one_measure_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            protocol_path = suite.path / "protocol.json"
            protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
            protocol["measures"] = [protocol["primary"], "AP", "MAP"]
            protocol_path.write_text(json.dumps(protocol), encoding="utf-8")

            code, output = suite.compare()

            self.assertEqual(code, 1)
            self.assertIn("name the same measure", output)

    def test_a_few_queries_are_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite = make_suite(root)
            few = "".join(f"{q} 0 good-{q} 1\n{q} 0 bad-{q} 0\n" for q in QUERIES[:4])
            (suite / "dev.qrels").write_text(few, encoding="utf-8")
            runs = [
                write_run(root / f"{n}.run", {q: r for q in QUERIES[:4]})
                for n, r in (("bm25", "bad"), ("dense", "good"))
            ]

            output = run_script("compare_runs.py", suite, *runs).stdout

            self.assertIn("Only 4 queries", output)

    def test_the_json_file_must_be_new_and_is_checked_before_the_confirm_run_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            run_script("protocol.py", "lock", suite.path)
            victim, numbers = Path(tmp) / "victim.txt", Path(tmp) / "numbers.json"
            victim.write_text("keep\n", encoding="utf-8")
            numbers.symlink_to(victim)

            code, output = suite.compare("--confirm", "--json", numbers)

            self.assertEqual(code, 1)
            self.assertIn("give a new file for --json", output)
            self.assertEqual(victim.read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((suite.holdout / "confirm-runs.jsonl").exists())

    def test_a_threshold_in_the_primary_measure_counts_queries_without_relevant_documents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            protocol_path = suite.path / "protocol.json"
            protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
            protocol["primary"] = "AP(rel=2)"
            protocol["measures"] = ["AP(rel=2)"]
            protocol_path.write_text(json.dumps(protocol), encoding="utf-8")

            report = suite.compare()[1]

            self.assertIn("12 queries (12 without a document AP(rel=2) counts as relevant)", report)

    def test_a_few_queries_and_an_undefined_test_are_warned_about_in_the_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite = make_suite(root)
            protocol = json.loads((suite / "protocol.json").read_text(encoding="utf-8"))
            (suite / "protocol.json").write_text(json.dumps({**protocol, "test": "t"}), encoding="utf-8")
            few = "".join(f"{q} 0 good-{q} 1\n{q} 0 bad-{q} 0\n" for q in QUERIES[:6])
            (suite / "dev.qrels").write_text(few, encoding="utf-8")
            runs = [
                write_run(root / f"{n}.run", {q: r for q in QUERIES[:6]})
                for n, r in (("bm25", "bad"), ("dense", "good"))
            ]
            numbers = root / "numbers.json"

            run_script("compare_runs.py", suite, *runs, "--json", numbers)
            written = json.loads(numbers.read_text(encoding="utf-8"))

            self.assertIn("Only 6 queries", written["warnings"][0])
            self.assertIn("t test is undefined", written["warnings"][1])
            self.assertIsNone(written["comparisons"]["dense"]["p_value"])
            self.assertEqual(written["comparisons"]["dense"]["decision"], "no decision")

    def test_a_confirm_log_link_is_not_followed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = Suite(Path(tmp))
            victim = Path(tmp) / "victim.txt"
            victim.write_text("keep\n", encoding="utf-8")
            (suite.holdout / "confirm-runs.jsonl").symlink_to(victim)
            run_script("protocol.py", "lock", suite.path)

            code, _ = suite.compare("--confirm")

            self.assertNotEqual(code, 0)
            self.assertEqual(victim.read_text(encoding="utf-8"), "keep\n")


if __name__ == "__main__":
    unittest.main()
