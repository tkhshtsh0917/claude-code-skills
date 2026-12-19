"""The timing comparison of the performance bundle: the rule, the refusals and the warnings."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.support import PERFORMANCE_SCRIPTS, importable

importable(PERFORMANCE_SCRIPTS)

from compare_timings import compare  # noqa: E402
from timing_files import TimingError  # noqa: E402
from timing_stats import Ratio, decide, ratio  # noqa: E402

SLOW = [1.00, 1.02, 0.99, 1.01, 1.03, 0.98, 1.00, 1.02, 1.01, 0.99]


def record(name: str, seconds: list[float], **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema": 1,
        "name": name,
        "command": ["bench", name],
        "mode": "wall",
        "min_improvement": 0.05,
        "finished_epoch": 1000.0,
        "pair": "same-pair",
        "environment": {"machine_id": "m1", "gpu": [], "tmpdir_id": "t1", "git": None, "packages": {}},
        "runs": [{"seconds": value, "peak_rss_bytes": 2**20} for value in seconds],
    }
    return {**base, **changes}


class DecisionTest(unittest.TestCase):
    def test_faster_needs_the_whole_interval_past_the_improvement_set_in_advance(self) -> None:
        clearly = compare(record("old", SLOW), record("new", [value * 0.8 for value in SLOW]))
        barely = compare(record("old", SLOW), record("new", [value * 0.97 for value in SLOW]))
        worse = compare(record("old", SLOW), record("new", [value * 1.2 for value in SLOW]))

        self.assertEqual(
            (clearly["decision"], barely["decision"], worse["decision"]), ("faster", "no decision", "slower")
        )
        self.assertLess(clearly["ratio"]["high"], 0.95)
        self.assertEqual(clearly["warnings"], [])

    def test_the_rule_is_the_first_files(self) -> None:
        strict = record("old", SLOW, min_improvement=0.3)
        result = compare(strict, record("new", [value * 0.8 for value in SLOW], min_improvement=0.0))

        self.assertEqual(result["decision"], "no decision")
        self.assertTrue(any("first file's rule" in warning for warning in result["warnings"]))

    def test_the_interval_is_the_same_every_time_and_holds_the_ratio(self) -> None:
        first, second = ratio(SLOW, [v * 0.9 for v in SLOW]), ratio(SLOW, [v * 0.9 for v in SLOW])

        self.assertEqual(first, second)
        self.assertTrue(first.low <= first.value <= first.high)
        self.assertEqual(decide(Ratio(1.0, 1.0, 1.0), 0.0), "no decision")


class ComparabilityTest(unittest.TestCase):
    def test_other_machines_modes_and_too_few_runs_are_refused(self) -> None:
        other: dict[str, Any] = {"machine_id": "m2", "gpu": [], "tmpdir_id": "t1", "git": None, "packages": {}}
        cases = [
            (record("new", SLOW, environment=other), "different machines"),
            (record("new", SLOW, mode="reported"), "wall time and the other"),
            (record("new", SLOW[:4]), "fewer than 5 runs in new"),
        ]
        for after, expected in cases:
            with self.assertRaisesRegex(TimingError, expected):
                compare(record("old", SLOW), after)

    def test_unsteady_runs_are_reported(self) -> None:
        unsteady = [0.50, 0.82, 2.16, 0.61, 0.95, 0.70, 1.40, 0.55, 0.88, 0.77]
        result = compare(record("old", unsteady), record("new", [value * 0.04 for value in SLOW]))

        self.assertEqual(result["decision"], "faster")
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("runs of old spread widely (slowest 4.3x", result["warnings"][0])

    def test_what_weakens_a_comparison_is_said(self) -> None:
        git = {"commit": "abc", "dirty": False}
        environment = {"machine_id": "m1", "gpu": [], "tmpdir_id": "t2", "git": git, "packages": {"torch": "2.15.0"}}
        before = record("old", SLOW, pair=None, environment={**environment, "tmpdir_id": "t1", "packages": {}})
        after = record("new", SLOW[:6], pair=None, finished_epoch=1000.0 + 7200, environment=environment)

        warnings = " | ".join(compare(before, after)["warnings"])

        for expected in ("2.0 h apart", "temporary folders", "only 6 runs", "same commit", "package versions differ"):
            self.assertIn(expected, warnings)


class CommandLineTest(unittest.TestCase):
    def test_the_report_and_the_json_agree_and_the_json_is_never_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, seconds in (("old", SLOW), ("new", [value * 0.8 for value in SLOW])):
                (folder / f"{name}.json").write_text(json.dumps(record(name, seconds)), encoding="utf-8")
            command = [sys.executable, "-I", str(PERFORMANCE_SCRIPTS / "compare_timings.py"), "old.json", "new.json"]

            done = subprocess.run([*command, "--json", "result.json"], cwd=folder, capture_output=True, text=True)
            again = subprocess.run([*command, "--json", "result.json"], cwd=folder, capture_output=True, text=True)

            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("- Decision: faster", done.stdout)
            self.assertIn("in alternating order", done.stdout)
            self.assertEqual(json.loads((folder / "result.json").read_text(encoding="utf-8"))["decision"], "faster")
            self.assertEqual(again.returncode, 1)
            self.assertIn("give a new file", again.stderr)

    def test_other_measurements_of_the_same_command_are_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            files = (("old", SLOW, "old"), ("new", [v * 0.8 for v in SLOW], "new"), ("new-first-try", SLOW, "new"))
            for name, seconds, label in files:
                body = record(name, seconds, command=["bench", label])
                (folder / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")
            command = [sys.executable, "-I", str(PERFORMANCE_SCRIPTS / "compare_timings.py"), "old.json", "new.json"]

            done = subprocess.run(command, cwd=folder, capture_output=True, text=True)

            self.assertIn("new.json's command was also measured in new-first-try.json", done.stdout)
            self.assertNotIn("old.json's command", done.stdout)

    def test_files_that_do_not_say_where_they_were_measured_are_refused(self) -> None:
        complete: dict[str, Any] = {"machine_id": "m1", "gpu": [], "tmpdir_id": "t1", "git": None, "packages": {}}
        lacking: tuple[dict[str, Any], ...] = (
            {},
            {**complete, "machine_id": ""},
            {**complete, "machine_id": None},
            {**complete, "gpu": None},
        )
        for environment in lacking:
            with self.subTest(environment=environment), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                for name, seconds in (("old", SLOW), ("new", [value * 0.5 for value in SLOW])):
                    body = record(name, seconds, environment=environment)
                    (folder / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")
                command = [
                    sys.executable,
                    "-I",
                    str(PERFORMANCE_SCRIPTS / "compare_timings.py"),
                    "old.json",
                    "new.json",
                ]

                done = subprocess.run([*command, "--json", "out.json"], cwd=folder, capture_output=True, text=True)

                self.assertEqual(done.returncode, 1)
                self.assertIn("does not say which machine and GPUs", done.stderr)
                self.assertNotIn("Decision", done.stdout)
                self.assertFalse((folder / "out.json").exists())

    def test_a_file_that_is_not_a_timing_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "old.json").write_text(json.dumps(record("old", SLOW)), encoding="utf-8")
            (folder / "bad.json").write_text('{"runs": [{"seconds": -1}]}', encoding="utf-8")
            command = [sys.executable, "-I", str(PERFORMANCE_SCRIPTS / "compare_timings.py"), "old.json", "bad.json"]

            done = subprocess.run(command, cwd=folder, capture_output=True, text=True)

            self.assertEqual(done.returncode, 1)
            self.assertIn("not a timing file", done.stderr)


if __name__ == "__main__":
    unittest.main()
