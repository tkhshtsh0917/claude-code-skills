"""Evaluation cases from the Astra re-check of 2026-12-17: Holm with undefined p-values, held-out qrels,
runs for another split, damaged locks and the confirm runs' log."""

from __future__ import annotations

import itertools
import json
import math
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

from paired_stats import holm  # noqa: E402


class HolmTest(unittest.TestCase):
    def test_undefined_p_values_do_not_depend_on_the_order(self) -> None:
        values = [0.01, math.nan, 0.03, math.nan, 0.2]
        expected = {0.01: 0.05, 0.03: 0.12, 0.2: 0.6}

        for order in itertools.permutations(range(len(values))):
            adjusted = holm([values[index] for index in order])
            for position, index in enumerate(order):
                p_value = values[index]
                with self.subTest(order=order, p_value=p_value):
                    if math.isnan(p_value):
                        self.assertTrue(math.isnan(adjusted[position]))
                    else:
                        self.assertAlmostEqual(adjusted[position], expected[p_value])

    def test_without_undefined_values_nothing_changes(self) -> None:
        self.assertEqual(holm([0.6, 0.9]), [1.0, 1.0])
        self.assertTrue(all(math.isnan(value) for value in holm([math.nan, math.nan])))


class CompareChecksTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "holdout" / "confirm-runs.jsonl"

    def runs(self, baseline: dict[str, str], candidate: dict[str, str]) -> tuple[Path, Path]:
        return write_run(self.root / "bm25.run", baseline), write_run(self.root / "candidate.run", candidate)

    def test_the_report_does_not_depend_on_the_order_of_the_runs(self) -> None:
        suite = make_suite(self.root, test="t")
        base, candidate = self.runs(dict.fromkeys(QUERIES, "bad"), {q: "good" if q != "q1" else "bad" for q in QUERIES})
        uniform = write_run(self.root / "uniform.run", dict.fromkeys(QUERIES, "good"))
        reports = []
        for index, order in enumerate([(uniform, candidate), (candidate, uniform)]):
            out = self.root / f"{index}.json"
            self.assertEqual(run_script("compare_runs.py", suite, base, *order, "--json", out).returncode, 0)
            reports.append(json.loads(out.read_text(encoding="utf-8"))["comparisons"])

        self.assertEqual(reports[0], reports[1])
        self.assertEqual(reports[0]["candidate"]["decision"], "better")
        self.assertIsNone(reports[0]["uniform"]["p_adjusted"])

    def test_a_run_for_another_split_stops_before_a_confirm_run_is_counted(self) -> None:
        suite = make_suite(self.root)
        base, candidate = self.runs({"dev-" + q: "good" for q in QUERIES}, dict.fromkeys(QUERIES, "bad"))
        run_script("protocol.py", "lock", suite)

        done = run_script("compare_runs.py", suite, base, candidate, "--confirm")

        self.assertEqual(done.returncode, 1)
        self.assertIn("bm25: none of its queries (12) is among the 12 judged", done.stderr)
        self.assertFalse(self.log.exists())

    def test_bad_json_targets_stop_before_a_confirm_run_is_counted(self) -> None:
        suite = make_suite(self.root)
        base, candidate = self.runs(dict.fromkeys(QUERIES, "bad"), dict.fromkeys(QUERIES, "good"))
        run_script("protocol.py", "lock", suite)

        missing = run_script("compare_runs.py", suite, base, candidate, "--confirm", "--json", self.root / "no/o.json")
        reserved = run_script("compare_runs.py", suite, base, candidate, "--json", self.log)

        self.assertIn("is not an existing folder", missing.stderr)
        self.assertIn("is where confirm runs are counted", reserved.stderr)
        self.assertFalse(self.log.exists())

    def test_a_damaged_log_asks_for_a_restore(self) -> None:
        suite = make_suite(self.root)
        base, candidate = self.runs(dict.fromkeys(QUERIES, "bad"), dict.fromkeys(QUERIES, "good"))
        run_script("protocol.py", "lock", suite)
        self.log.write_text("{\n", encoding="utf-8")

        done = run_script("compare_runs.py", suite, base, candidate, "--confirm")

        self.assertEqual(done.returncode, 1)
        self.assertIn("restore it from a backup", done.stderr)
        self.assertEqual(self.log.read_text(encoding="utf-8"), "{\n")


class LockChecksTest(unittest.TestCase):
    def test_the_dev_and_confirm_qrels_must_be_different_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp), dev={"qrels": "../holdout/./confirm.qrels"})
            done = run_script("protocol.py", "lock", suite)

            self.assertEqual(done.returncode, 1)
            self.assertIn("the dev and confirm qrels are the same file", done.stderr)
            self.assertFalse((suite / "protocol.lock").exists())

    def test_a_lock_with_a_damaged_date_or_count_is_not_trusted(self) -> None:
        impossible = ("2026-99-99T99:99:99Z", "2026-02-30T00:00:00Z", "2025-02-29T12:00:00Z", "2026-12-19T24:00:00Z")
        dates: list[dict[str, object]] = [
            {"locked_at": value} for value in (None, "yesterday", "2026-12-19T23:59:60Z", *impossible)
        ]
        changes: list[dict[str, object]] = [*dates, {"revisions": -1}, {"revisions": True}]
        for change in changes:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                suite = make_suite(Path(tmp))
                run_script("protocol.py", "lock", suite)
                lock = suite / "protocol.lock"
                lock.write_text(json.dumps({**json.loads(lock.read_text(encoding="utf-8")), **change}), "utf-8")

                self.assertEqual(run_script("protocol.py", "status", suite).returncode, 1)
                self.assertIn("cannot be read", run_script("protocol.py", "lock", suite, "--revise").stderr)
                self.assertEqual(json.loads(lock.read_text(encoding="utf-8"))["revisions"], change.get("revisions", 0))

    def test_a_lock_dated_on_a_leap_day_or_at_the_last_second_is_sound(self) -> None:
        for value in ("2024-02-29T12:00:00Z", "2026-12-31T23:59:59Z", "2026-01-01T00:00:00Z"):
            with self.subTest(locked_at=value), tempfile.TemporaryDirectory() as tmp:
                suite = make_suite(Path(tmp))
                run_script("protocol.py", "lock", suite)
                lock = suite / "protocol.lock"
                lock.write_text(
                    json.dumps({**json.loads(lock.read_text(encoding="utf-8")), "locked_at": value}), "utf-8"
                )

                status = run_script("protocol.py", "status", suite, "--confirm")
                revised = run_script("protocol.py", "lock", suite, "--revise")

                self.assertEqual(status.returncode, 0, status.stdout)
                self.assertIn(f"locked at {value}", status.stdout)
                self.assertIn("(revision 1)", revised.stdout)


if __name__ == "__main__":
    unittest.main()
