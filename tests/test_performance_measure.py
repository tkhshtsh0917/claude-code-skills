"""The timing script of the performance bundle: what it records and what it refuses."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import PERFORMANCE_SCRIPTS, importable

importable(PERFORMANCE_SCRIPTS)

from machine import mac_gpus  # noqa: E402

QUICK = [sys.executable, "-c", "pass"]
REPORTING = [sys.executable, "-c", 'print("loading"); print("{\\"seconds\\": 0.25}")']


def measure(folder: Path, *args: object) -> subprocess.CompletedProcess:
    command = [sys.executable, "-I", str(PERFORMANCE_SCRIPTS / "measure.py"), *map(str, args)]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True)


class MeasureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def record(self, name: str) -> dict:
        return json.loads((self.folder / ".performance" / f"{name}.json").read_text(encoding="utf-8"))

    def test_a_run_records_each_timing_the_rule_and_the_machine(self) -> None:
        done = measure(self.folder, "run", "baseline", "--runs", 3, "--min-improvement", 0.1, "--", *QUICK)

        self.assertEqual(done.returncode, 0, done.stderr)
        record = self.record("baseline")
        self.assertEqual(len(record["runs"]), 3)
        self.assertTrue(all(run["seconds"] > 0 and run["peak_rss_bytes"] > 0 for run in record["runs"]))
        self.assertEqual((record["mode"], record["min_improvement"], record["pair"]), ("wall", 0.1, None))
        self.assertEqual(record["command"], QUICK)
        self.assertIn("machine_id", record["environment"])

    def test_a_measurement_is_never_replaced(self) -> None:
        measure(self.folder, "run", "baseline", "--runs", 1, "--", *QUICK)
        before = (self.folder / ".performance/baseline.json").read_text(encoding="utf-8")

        again = measure(self.folder, "run", "baseline", "--runs", 1, "--", *QUICK)

        self.assertEqual(again.returncode, 1)
        self.assertIn("never replaced", again.stderr)
        self.assertEqual((self.folder / ".performance/baseline.json").read_text(encoding="utf-8"), before)

    def test_a_failing_command_leaves_no_file_and_shows_its_error(self) -> None:
        failing = [sys.executable, "-c", "import sys; sys.exit('broken benchmark')"]

        done = measure(self.folder, "run", "baseline", "--runs", 2, "--", *failing)

        self.assertEqual(done.returncode, 1)
        self.assertIn("broken benchmark", done.stderr)
        self.assertFalse((self.folder / ".performance/baseline.json").exists())

    def test_a_command_past_the_time_limit_is_stopped(self) -> None:
        slow = [sys.executable, "-c", "import time; time.sleep(30)"]

        done = measure(self.folder, "run", "slow", "--runs", 1, "--warmup", 0, "--timeout", 0.5, "--", *slow)

        self.assertEqual(done.returncode, 1)
        self.assertIn("time limit", done.stderr)

    def test_reported_seconds_come_from_the_last_output_line(self) -> None:
        done = measure(self.folder, "run", "step", "--runs", 2, "--reported", "--", *REPORTING)

        self.assertEqual(done.returncode, 0, done.stderr)
        record = self.record("step")
        self.assertEqual((record["mode"], [run["seconds"] for run in record["runs"]]), ("reported", [0.25, 0.25]))

        silent = measure(self.folder, "run", "silent", "--runs", 1, "--reported", "--", *QUICK)
        self.assertIn("last output line must be JSON", silent.stderr)

    def test_a_pair_alternates_and_marks_both_files(self) -> None:
        log = self.folder / "order.txt"
        script = "import sys; open(sys.argv[1], 'a').write(sys.argv[2])"
        commands = [f'"{sys.executable}" -c "{script}" "{log}" {label}' for label in "AB"]

        done = measure(
            self.folder, "pair", "old", "new", "--before", commands[0], "--after", commands[1], "--runs", 4, "--warmup", 0
        )  # fmt: skip

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(log.read_text(encoding="utf-8"), "ABBAABBA")
        self.assertTrue(self.record("old")["pair"])
        self.assertEqual(self.record("old")["pair"], self.record("new")["pair"])

    def test_names_and_linked_folders_are_checked_before_anything_runs(self) -> None:
        marker = self.folder / "ran"
        touch = [sys.executable, "-c", f"open({str(marker)!r}, 'w')"]
        elsewhere = self.folder / "elsewhere"
        elsewhere.mkdir()
        (self.folder / ".performance").symlink_to(elsewhere)

        linked = measure(self.folder, "run", "baseline", "--runs", 1, "--", *touch)
        named = measure(self.folder, "run", "../escape", "--dir", "out", "--runs", 1, "--", *touch)

        self.assertIn("symbolic link", linked.stderr)
        self.assertIn("is not a name", named.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(list(elsewhere.iterdir()), [])


class MacGpuTest(unittest.TestCase):
    def test_only_the_model_and_cores_are_kept(self) -> None:
        display = {"_name": "Color LCD", "_spdisplays_display-serial-number": "0000"}
        gpu = {"_name": "Apple M5 Pro", "sppci_device_type": "spdisplays_gpu", "sppci_model": "Apple M5 Pro",
               "sppci_cores": "16", "spdisplays_ndrvs": [display]}  # fmt: skip
        report = {"SPDisplaysDataType": [gpu, {"sppci_device_type": "spdisplays_display"}]}

        self.assertEqual(mac_gpus(report), ["Apple M5 Pro, 16 GPU cores"])
        self.assertEqual(mac_gpus({}), [])


if __name__ == "__main__":
    unittest.main()
