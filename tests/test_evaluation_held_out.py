"""The confirm split stays held out: no development step reads its qrels, and nothing else takes its log's name."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from tests.evaluation_suite import QUERIES, make_suite, run_script, write_run

try:
    import ir_measures  # noqa: F401
    import scipy  # noqa: F401
except ImportError as missing:
    raise unittest.SkipTest(
        "needs ir_measures and scipy (check.sh runs these tests in the tool environment)"
    ) from missing


class HeldOutTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def runs(self) -> tuple[Path, Path]:
        good, bad = dict.fromkeys(QUERIES, "good"), dict.fromkeys(QUERIES, "bad")
        return write_run(self.root / "bm25.run", bad), write_run(self.root / "candidate.run", good)

    def test_no_step_reads_confirm_qrels_that_are_also_the_dev_qrels(self) -> None:
        suite = make_suite(self.root, dev={"qrels": "../holdout/./confirm.qrels"})
        base, candidate = self.runs()

        for inside in (True, False):
            scored = run_script("compare_runs.py", suite, base, candidate, inside_claude_code=inside)
            status = run_script("protocol.py", "status", suite, inside_claude_code=inside)
            with self.subTest(inside_claude_code=inside):
                self.assertEqual((scored.returncode, scored.stdout), (1, ""))
                self.assertIn("the dev and confirm qrels are the same file", scored.stderr)
                self.assertIn("the dev and confirm qrels are the same file", status.stderr)

    def test_a_hard_link_to_the_confirm_qrels_is_the_same_file(self) -> None:
        suite = make_suite(self.root)
        (suite / "dev.qrels").unlink()
        os.link(self.root / "holdout" / "confirm.qrels", suite / "dev.qrels")

        scored = run_script("compare_runs.py", suite, *self.runs(), inside_claude_code=True)

        self.assertEqual((scored.returncode, scored.stdout), (1, ""))

    def test_frozen_may_not_list_the_confirm_qrels(self) -> None:
        suite = make_suite(self.root, frozen=["queries.tsv", "../holdout/confirm.qrels"])

        locked = run_script("protocol.py", "lock", suite)
        scored = run_script("compare_runs.py", suite, *self.runs(), inside_claude_code=True)

        self.assertEqual(locked.returncode, 1)
        self.assertIn("'frozen' lists the confirm qrels (../holdout/confirm.qrels)", locked.stderr)
        self.assertFalse((suite / "protocol.lock").exists())
        self.assertEqual((scored.returncode, scored.stdout), (1, ""))

    def test_development_runs_work_where_the_confirm_qrels_are_absent(self) -> None:
        suite = make_suite(self.root)
        self.assertEqual(run_script("protocol.py", "lock", suite).returncode, 0)
        (self.root / "holdout" / "confirm.qrels").rename(self.root / "moved-away.qrels")
        (self.root / "holdout").rmdir()

        scored = run_script("compare_runs.py", suite, *self.runs(), inside_claude_code=True)
        status = run_script("protocol.py", "status", suite, inside_claude_code=True)

        self.assertEqual(scored.returncode, 0, scored.stderr)
        self.assertIn("- Mode: development", scored.stdout)
        self.assertEqual(status.returncode, 0, status.stdout)

    def test_the_log_name_is_reserved_whatever_its_case(self) -> None:
        suite = make_suite(self.root)
        base, candidate = self.runs()
        run_script("protocol.py", "lock", suite)
        holdout, elsewhere = self.root / "holdout", self.root / "reports"
        elsewhere.mkdir()

        for name in ("confirm-runs.jsonl", "Confirm-runs.jsonl", "CONFIRM-RUNS.JSONL"):
            with self.subTest(name=name):
                refused = run_script("compare_runs.py", suite, base, candidate, "--json", holdout / name)
                self.assertIn("is where confirm runs are counted", refused.stderr)
        self.assertEqual(sorted(os.listdir(holdout)), ["confirm.qrels"])

        allowed = [holdout / "dev-report.json", elsewhere / "Confirm-runs.jsonl"]
        for path in allowed:
            self.assertEqual(run_script("compare_runs.py", suite, base, candidate, "--json", path).returncode, 0)
        confirmed = run_script("compare_runs.py", suite, base, candidate, "--confirm")
        self.assertEqual(confirmed.returncode, 0, confirmed.stderr)
        self.assertIn("CONFIRMATION run 1", confirmed.stdout)


if __name__ == "__main__":
    unittest.main()
