"""The protocol lock of the evaluation scripts: what it covers and when it counts as broken."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.evaluation_suite import PROTOCOL, make_suite, run_script
from tests.support import EVALUATION_SCRIPTS, importable

importable(EVALUATION_SCRIPTS)

from protocol_files import ProtocolError, load_protocol, lock_state  # noqa: E402


def run_protocol(*args: object) -> subprocess.CompletedProcess:
    return run_script("protocol.py", *args)


class ProtocolTest(unittest.TestCase):
    def test_valid_protocol_loads_and_bad_ones_say_why(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            self.assertEqual(load_protocol(suite)["primary"], "nDCG@10")

        cases: list[tuple[dict[str, object], str]] = [
            ({"primary": "MAP"}, "'primary' must be one of 'measures'"),
            ({"alpha": 1}, "'alpha' must be between 0 and 1"),
            ({"min_effect": True}, "'min_effect' must be a number"),
            ({"test": "wilcoxon"}, "'test' must be one of"),
            ({"dev": {}}, "'dev' must have a 'qrels' path"),
        ]
        for changes, expected in cases:
            with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ProtocolError, expected):
                load_protocol(make_suite(Path(tmp), **changes))

    def test_protocol_prose_is_required(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            (suite / "protocol.md").write_text("  \n", encoding="utf-8")
            with self.assertRaisesRegex(ProtocolError, "missing or empty"):
                load_protocol(suite)

    def test_lock_covers_protocol_qrels_and_frozen_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            self.assertEqual(run_protocol("status", suite).returncode, 1)
            self.assertEqual(run_protocol("lock", suite).returncode, 0)
            self.assertEqual(run_protocol("status", suite, "--confirm").returncode, 0)

            for name in ("protocol.json", "protocol.md", "dev.qrels", "queries.tsv"):
                original = (suite / name).read_text(encoding="utf-8")
                (suite / name).write_text(original + " ", encoding="utf-8")
                self.assertIn(name, lock_state(suite, PROTOCOL, confirm=False).changed)
                (suite / name).write_text(original, encoding="utf-8")
            self.assertTrue(lock_state(suite, PROTOCOL, confirm=False).intact)

    def test_confirm_files_are_checked_only_on_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            run_protocol("lock", suite)
            (Path(tmp) / "holdout" / "confirm.qrels").write_text("q9 0 d9 0\n", encoding="utf-8")

            unchecked = lock_state(suite, PROTOCOL, confirm=False)
            self.assertTrue(unchecked.intact)
            self.assertEqual(unchecked.unchecked, ["confirm:../holdout/confirm.qrels"])
            self.assertEqual(lock_state(suite, PROTOCOL, confirm=True).changed, ["confirm:../holdout/confirm.qrels"])

    def test_a_second_lock_needs_revise_and_is_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            run_protocol("lock", suite)
            again = run_protocol("lock", suite)
            self.assertEqual(again.returncode, 1)
            self.assertIn("--revise", again.stderr)

            self.assertEqual(run_protocol("lock", suite, "--revise").returncode, 0)
            self.assertEqual(lock_state(suite, PROTOCOL, confirm=True).revisions, 1)

    def test_a_damaged_lock_is_not_replaced_as_a_first_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            run_protocol("lock", suite)
            run_protocol("lock", suite, "--revise")
            (suite / "protocol.lock").write_text("{", encoding="utf-8")

            again = run_protocol("lock", suite)
            status = run_protocol("status", suite)

            self.assertEqual(again.returncode, 1)
            self.assertIn("cannot be read", again.stderr)
            self.assertEqual((suite / "protocol.lock").read_text(encoding="utf-8"), "{")
            self.assertIn("protocol.lock cannot be read", status.stdout)

    def test_claude_code_cannot_lock_but_can_read_the_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            refused = run_script("protocol.py", "lock", suite, inside_claude_code=True)
            self.assertEqual(refused.returncode, 1)
            self.assertIn("your own terminal, outside Claude Code", refused.stderr)
            self.assertFalse((suite / "protocol.lock").exists())

            run_protocol("lock", suite)
            self.assertEqual(run_script("protocol.py", "status", suite, inside_claude_code=True).returncode, 0)

    def test_lock_fails_when_a_file_cannot_be_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            (Path(tmp) / "holdout" / "confirm.qrels").unlink()
            result = run_protocol("lock", suite)
            self.assertEqual(result.returncode, 1)
            self.assertIn("your own terminal", result.stderr)
            self.assertFalse((suite / "protocol.lock").exists())

    def test_the_lock_replaces_a_planted_link_instead_of_writing_through_it(self) -> None:
        # The user runs the lock outside the sandbox; a sandboxed command could plant the link.
        with tempfile.TemporaryDirectory() as tmp:
            suite, victim = make_suite(Path(tmp)), Path(tmp) / "victim.json"
            victim.write_text("{}", encoding="utf-8")
            (suite / "protocol.lock").symlink_to(victim)

            self.assertEqual(run_protocol("lock", suite, "--revise").returncode, 1)  # unreadable as a lock
            self.assertEqual(victim.read_text(encoding="utf-8"), "{}")

            valid = Path(tmp) / "valid.lock"
            (suite / "protocol.lock").unlink()
            run_protocol("lock", suite)
            (suite / "protocol.lock").rename(valid)
            (suite / "protocol.lock").symlink_to(valid)
            before = valid.read_text(encoding="utf-8")

            self.assertEqual(run_protocol("lock", suite, "--revise").returncode, 0)

            self.assertEqual(valid.read_text(encoding="utf-8"), before)
            self.assertFalse((suite / "protocol.lock").is_symlink())

    def test_claude_code_cannot_check_the_confirm_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            run_protocol("lock", suite)

            refused = run_script("protocol.py", "status", suite, "--confirm", inside_claude_code=True)

            self.assertEqual(refused.returncode, 1)
            self.assertIn("your own terminal", refused.stderr)

    def test_an_unreadable_confirm_file_is_named_as_such(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suite = make_suite(Path(tmp))
            run_protocol("lock", suite)
            (Path(tmp) / "holdout" / "confirm.qrels").unlink()

            self.assertEqual(
                lock_state(suite, PROTOCOL, confirm=True).changed, ["confirm:../holdout/confirm.qrels (cannot be read)"]
            )


if __name__ == "__main__":
    unittest.main()
