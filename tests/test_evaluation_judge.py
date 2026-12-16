"""judge_agreement.py: agreement with human labels, and the PPI++ estimate that uses the judge."""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import EVALUATION_SCRIPTS, importable

try:
    import numpy as np
    import scipy  # noqa: F401
except ImportError as missing:
    raise unittest.SkipTest("needs numpy and scipy (check.sh runs these tests in the tool environment)") from missing

importable(EVALUATION_SCRIPTS)

from judge_agreement import analyse, read_labels  # noqa: E402
from judge_stats import corrected_mean, wilson  # noqa: E402


def write(path: Path, header: str, rows: list[str]) -> Path:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


class EstimateTest(unittest.TestCase):
    def test_the_estimate_follows_the_plug_in_formula(self) -> None:
        human, judged, others = [1.0, 0.0, 1.0, 1.0, 0.0, 1.0], [1.0, 0.0, 1.0, 0.0, 0.0, 1.0], [1.0, 0.0, 0.0, 1.0]
        n, big_n = len(human), len(others)
        weight = statistics.covariance(human, judged) / ((1 + n / big_n) * statistics.variance(judged + others))
        value = statistics.mean(human) + weight * (statistics.mean(others) - statistics.mean(judged))

        result = corrected_mean(np.array(human), np.array(judged), np.array(others), 0.05)

        self.assertAlmostEqual(result.weight, weight)
        self.assertAlmostEqual(result.ppi.value, value)

    def test_a_judge_that_ignores_the_items_falls_back_to_the_human_labels(self) -> None:
        human = np.array([1.0, 0.0, 1.0, 1.0, 0.0])
        for judged in (np.ones(5), 1 - human):  # constant, then opposite to the humans
            with self.subTest(judged=judged.tolist()):
                result = corrected_mean(human, judged, np.array([1.0, 0.0, 1.0]), 0.05)

                self.assertEqual(result.weight, 0.0)
                self.assertAlmostEqual(result.ppi.value, result.classical.value)

    def test_a_good_judge_narrows_the_interval_and_keeps_its_coverage(self) -> None:
        rng = np.random.default_rng(20261213)
        covered, ratios, truth = 0, [], 0.3
        for _ in range(400):
            labels = (rng.random(2200) < truth).astype(float)
            correct = rng.random(2200) < 0.9
            judge = np.where(correct, labels, 1 - labels)
            result = corrected_mean(labels[:200], judge[:200], judge[200:], 0.05)
            covered += result.ppi.low <= truth <= result.ppi.high
            ratios.append(result.width_ratio)

        self.assertGreater(covered / 400, 0.91)
        self.assertLess(float(np.mean(ratios)), 0.8)

    def test_the_wilson_interval_stays_inside_zero_and_one(self) -> None:
        none, every = wilson(0, 10, 0.05), wilson(10, 10, 0.05)

        self.assertEqual((none.value, every.value), (0.0, 1.0))
        self.assertGreaterEqual(none.low, 0.0)
        self.assertLessEqual(every.high, 1.0)


class InputTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_yes_no_labels_get_the_confusion_counts_and_error_rates(self) -> None:
        labelled = {"a": (1.0, 1.0), "b": (0.0, 1.0), "c": (1.0, 0.0), "d": (0.0, 0.0), "e": (1.0, 1.0)}

        result = analyse(labelled, {"x": (1.0,), "y": (0.0,)}, 0.05)

        self.assertEqual(result["confusion"]["judge yes, human no"], 1)
        self.assertAlmostEqual(result["agreement"]["value"], 3 / 5)
        self.assertAlmostEqual(result["false_negative_rate"]["value"], 1 / 3)
        self.assertTrue(any("below 100" in note for note in result["notes"]))

    def test_yes_no_intervals_stay_inside_zero_and_one_and_constant_labels_are_flagged(self) -> None:
        labelled = {f"l{i}": (1.0, 1.0) for i in range(5)}

        result = analyse(labelled, {"x": (1.0,), "y": (0.0,)}, 0.05)

        self.assertLessEqual(result["ppi"]["high"], 1.0)
        self.assertGreaterEqual(result["ppi"]["low"], 0.0)
        self.assertTrue(any("every human label is the same" in note for note in result["notes"]))

    def test_scores_get_the_estimate_without_confusion_counts(self) -> None:
        labelled = {"a": (0.5, 0.4), "b": (0.9, 0.8), "c": (0.2, 0.3)}

        self.assertNotIn("confusion", analyse(labelled, {"x": (0.7,), "y": (0.1,)}, 0.05))

    def test_broken_input_is_refused(self) -> None:
        cases = {
            "repeated": ("item,human,judge", ["a,1,1", "a,0,0"], "appears twice"),
            "missing column": ("item,human", ["a,1"], "needs the columns"),
            "not a number": ("item,human,judge", ["a,yes,1"], "must be finite numbers"),
            "not finite": ("item,human,judge", ["a,nan,1"], "must be finite numbers"),
            "infinite": ("item,human,judge", ["a,1,inf"], "must be finite numbers"),
        }
        for name, (header, rows, message) in cases.items():
            with self.subTest(case=name), self.assertRaisesRegex(ValueError, message):
                read_labels(write(self.root / f"{name}.csv", header, rows), ("human", "judge"))

    def test_an_item_in_both_samples_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "in both files"):
            analyse({"a": (1.0, 1.0), "b": (0.0, 0.0)}, {"a": (1.0,), "c": (0.0,)}, 0.05)

    def test_the_command_reports_and_never_replaces_a_result_file(self) -> None:
        labelled = write(self.root / "l.csv", "item,human,judge", ["a,1,1", "b,0,0", "c,1,0", "d,0,0"])
        unlabelled = write(self.root / "u.csv", "item,judge", ["x,1", "y,0", "z,1"])
        out = self.root / "result.json"
        command = [sys.executable, "-I", str(EVALUATION_SCRIPTS / "judge_agreement.py"), str(labelled), str(unlabelled)]

        first = subprocess.run([*command, "--json", str(out)], capture_output=True, text=True)
        second = subprocess.run([*command, "--json", str(out)], capture_output=True, text=True)

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("with the judge (PPI++)", first.stdout)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["labelled"], 4)
        self.assertNotEqual(second.returncode, 0)

    def test_undefined_numbers_are_written_as_null(self) -> None:
        labelled = write(self.root / "l.csv", "item,human,judge", ["a,1,1", "b,1,1"])
        unlabelled = write(self.root / "u.csv", "item,judge", ["c,1", "d,1"])
        out = self.root / "result.json"
        command = [sys.executable, "-I", str(EVALUATION_SCRIPTS / "judge_agreement.py"), str(labelled), str(unlabelled)]

        done = subprocess.run([*command, "--json", str(out)], capture_output=True, text=True)

        self.assertEqual(done.returncode, 0, done.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertNotIn("NaN", text)
        self.assertIsNone(json.loads(text)["kappa"])


if __name__ == "__main__":
    unittest.main()
