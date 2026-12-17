"""Evaluation cases from the Astra re-check of 2026-12-17: locks of held-out qrels and damaged locks."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.evaluation_suite import make_suite, run_script


class LockChecksTest(unittest.TestCase):
    def test_the_dev_and_confirm_qrels_must_be_different_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp), dev={"qrels": "../holdout/./confirm.qrels"})
            done = run_script("protocol.py", "lock", suite)

            self.assertEqual(done.returncode, 1)
            self.assertIn("the dev and confirm qrels are the same file", done.stderr)
            self.assertFalse((suite / "protocol.lock").exists())

    def test_a_lock_with_a_damaged_date_or_count_is_not_trusted(self) -> None:
        for change in ({"locked_at": None}, {"locked_at": "yesterday"}, {"revisions": -1}, {"revisions": True}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                suite = make_suite(Path(tmp))
                run_script("protocol.py", "lock", suite)
                lock = suite / "protocol.lock"
                lock.write_text(json.dumps({**json.loads(lock.read_text(encoding="utf-8")), **change}), "utf-8")

                self.assertEqual(run_script("protocol.py", "status", suite).returncode, 1)
                self.assertIn("cannot be read", run_script("protocol.py", "lock", suite, "--revise").stderr)


if __name__ == "__main__":
    unittest.main()
