"""The numbers behind a run comparison: per-query scores, the paired test, the interval and Holm."""

from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from tests.evaluation_suite import QUERIES, make_suite, write_run
from tests.support import EVALUATION_SCRIPTS, importable

try:
    import ir_measures  # noqa: F401
    import scipy  # noqa: F401
except ImportError as missing:
    raise unittest.SkipTest(
        "needs ir_measures and scipy (check.sh runs these tests in the tool environment)"
    ) from missing

importable(EVALUATION_SCRIPTS)

from paired_stats import compare, holm, seed_for  # noqa: E402
from run_metrics import judged_measure, load_qrels, parse_measure, score_run  # noqa: E402


class RunMetricsTest(unittest.TestCase):
    def test_unanswered_queries_score_zero_and_are_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            (suite / "dev.qrels").write_text("q1 0 good-q1 1\nq2 0 good-q2 1\nq3 0 bad-q3 0\n", encoding="utf-8")
            run = write_run(Path(tmp) / "a.run", {"q1": "good", "q9": "good"})
            qrels = load_qrels(suite / "dev.qrels")
            scores = score_run(qrels, run, ["nDCG@10", "Judged@10"])

        self.assertEqual((qrels.query_ids, qrels.without_relevant), (["q1", "q2", "q3"], 1))
        self.assertEqual(scores.values["nDCG@10"], {"q1": 1.0, "q2": 0.0, "q3": 0.0})
        self.assertEqual((scores.missing, scores.extra), (2, 1))
        self.assertAlmostEqual(scores.mean("nDCG@10"), 1 / 3)
        self.assertEqual(scores.values["Judged@10"]["q1"], 0.5)

    def test_measures_are_read_without_the_parser_of_the_library(self) -> None:
        for text in ("nDCG@10", "R@100", "RR", "AP(rel=2)", "P(rel=2)@5", "Judged@10"):
            self.assertEqual(str(parse_measure(text)), text)
        for text in ("nDCG@ten", "NoSuchMeasure@10", "read_trec_run", "AP(2)", "nDCG(@10"):
            with self.assertRaises(ValueError):
                parse_measure(text)

    def test_judged_measure_follows_the_cutoff_of_the_primary(self) -> None:
        self.assertEqual(judged_measure("nDCG@10"), "Judged@10")
        self.assertEqual(judged_measure("R@100"), "Judged@100")
        self.assertIsNone(judged_measure("AP"))


class PairedStatsTest(unittest.TestCase):
    def options(self, test: str = "randomization") -> dict:
        return {"alpha": 0.05, "test": test, "seed": seed_for("test", "pair")}

    def test_a_consistent_gain_is_significant_and_its_interval_excludes_zero(self) -> None:
        baseline = [0.2, 0.4, 0.1, 0.5, 0.3, 0.2, 0.6, 0.4, 0.3, 0.1, 0.5, 0.2]
        system = [
            score + gain for score, gain in zip(baseline, [0.2, 0.1, 0.3, 0.2, 0.1, 0.3, 0.2, 0.1, 0.2, 0.3, 0.1, 0.2])
        ]
        for test in ("randomization", "t"):
            result = compare(system, baseline, **self.options(test))
            self.assertLess(result.p_value, 0.01)
            self.assertGreater(result.ci_low, 0)
            self.assertEqual((result.wins, result.losses, result.ties), (12, 0, 0))
        self.assertAlmostEqual(result.mean_diff, 2.3 / 12)

    def test_noise_around_zero_is_not_significant(self) -> None:
        baseline = [0.5] * 12
        system = [0.5 + shift for shift in [0.1, -0.1, 0.2, -0.2, 0.05, -0.05, 0.1, -0.1, 0.0, 0.0, 0.15, -0.15]]
        result = compare(system, baseline, **self.options())
        self.assertGreater(result.p_value, 0.5)
        self.assertLess(result.ci_low, 0)
        self.assertGreater(result.ci_high, 0)
        self.assertEqual(result.ties, 2)

    def test_same_comparison_gives_the_same_numbers(self) -> None:
        baseline, system = [0.1, 0.5, 0.3, 0.7, 0.2, 0.4], [0.3, 0.4, 0.6, 0.6, 0.5, 0.2]
        self.assertEqual(compare(system, baseline, **self.options()), compare(system, baseline, **self.options()))
        self.assertNotEqual(seed_for("test", "pair"), seed_for("test", "other"))

    def test_differences_without_spread_get_a_point_interval(self) -> None:
        same = compare([0.5] * 6, [0.5] * 6, **self.options())
        self.assertEqual((same.p_value, same.ci_low, same.ci_high), (1.0, 0.0, 0.0))

        shifted = compare([0.6] * 6, [0.5] * 6, **self.options())
        self.assertAlmostEqual(shifted.p_value, 2 / 2**6)  # exact: only the two uniform sign patterns are as extreme
        self.assertEqual(shifted.ci_low, shifted.ci_high)

        locked_t = compare([0.6] * 6, [0.5] * 6, **self.options("t"))  # not swapped for another test
        self.assertTrue(math.isnan(locked_t.p_value))
        self.assertIn("t test is undefined", locked_t.note)

    def test_fewer_than_two_queries_or_unequal_lengths_are_refused(self) -> None:
        for system, baseline in ([1.0], [0.0]), ([1.0, 0.5], [0.0]):
            with self.assertRaises(ValueError):
                compare(system, baseline, **self.options())

    def test_holm_adjusts_in_the_order_given(self) -> None:
        adjusted = holm([0.01, 0.04, 0.03])
        for value, expected in zip(adjusted, [0.03, 0.06, 0.06]):
            self.assertAlmostEqual(value, expected)
        self.assertEqual(holm([0.6, 0.9]), [1.0, 1.0])
        self.assertEqual(holm([]), [])
        self.assertEqual(len(QUERIES), 12)


if __name__ == "__main__":
    unittest.main()
