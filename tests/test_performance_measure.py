"""The timing script of the performance bundle: what it records and what it refuses."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import time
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

    def test_a_link_put_in_the_folders_place_while_measuring_is_not_written_through(self) -> None:
        (self.folder / "other").mkdir()
        swap = "import os; os.rename('.performance', 'before'); os.symlink('other', '.performance')"

        done = measure(self.folder, "run", "baseline", "--runs", 1, "--warmup", 0, "--", sys.executable, "-c", swap)

        self.assertEqual(done.returncode, 1)
        self.assertIn("is a symbolic link", done.stderr)
        self.assertIn("nothing was written", done.stderr)
        self.assertEqual(list((self.folder / "other").iterdir()), [])
        self.assertEqual([path.name for path in (self.folder / "before").iterdir()], [".machine-id"])

    def test_a_folder_the_command_removed_is_made_again(self) -> None:
        wipe = "import shutil; shutil.rmtree('.performance')"

        done = measure(self.folder, "run", "baseline", "--runs", 1, "--warmup", 0, "--", sys.executable, "-c", wipe)

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.folder / ".performance" / "baseline.json").is_file())

    def test_a_pair_needs_two_names(self) -> None:
        done = measure(self.folder, "pair", "x", "x", "--before", "true", "--after", "true", "--runs", 1)

        self.assertEqual(done.returncode, 2)
        self.assertIn("two different names", done.stderr)
        self.assertFalse((self.folder / ".performance").exists())

    def test_a_pair_whose_names_differ_only_in_case_is_refused_before_measuring(self) -> None:
        marker = self.folder / "ran"
        touch = f"{sys.executable} -c \"open({str(marker)!r}, 'w')\""

        done = measure(self.folder, "pair", "Run", "run", "--before", touch, "--after", touch, "--runs", 1)
        apart = measure(self.folder, "pair", "run-a", "run-b", "--before", "true", "--after", "true", "--runs", 1)

        self.assertEqual(done.returncode, 2)
        self.assertIn("differ only in letter case", done.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(apart.returncode, 0, apart.stderr)
        self.assertEqual(len(list((self.folder / ".performance").glob("run-*.json"))), 2)

    def test_the_time_limit_stops_the_whole_group_and_signals_are_named(self) -> None:
        marker = self.folder / "late"
        script = (
            f"import subprocess, sys, time; subprocess.Popen(['sh', '-c', 'sleep 2; touch {marker}']); time.sleep(30)"
        )
        stopped = measure(
            self.folder, "run", "slow", "--runs", 1, "--warmup", 0, "--timeout", 0.5, "--", sys.executable, "-c", script
        )
        crashed = measure(self.folder, "run", "crash", "--runs", 1, "--warmup", 0, "--", "sh", "-c", "kill -SEGV $$")

        self.assertIn("past the time limit of 0.5 s", stopped.stderr)
        self.assertIn("stopped by signal 11", crashed.stderr)
        self.assertNotIn("time limit", crashed.stderr)
        time.sleep(2.5)
        self.assertFalse(marker.exists(), "a child of the stopped command kept running")

    def test_the_machine_is_named_at_random_not_by_its_host_name(self) -> None:
        measure(self.folder, "run", "one", "--runs", 1, "--", *QUICK)
        measure(self.folder, "run", "two", "--runs", 1, "--", *QUICK)

        identity = (self.folder / ".performance/.machine-id").read_text(encoding="utf-8").strip()
        self.assertEqual(self.record("one")["environment"]["machine_id"], identity)
        self.assertEqual(self.record("two")["environment"]["machine_id"], identity)
        hashed = hashlib.sha256(platform.node().encode()).hexdigest()[:12]
        self.assertNotIn(hashed, (self.folder / ".performance/one.json").read_text(encoding="utf-8"))

    def test_untracked_files_do_not_count_as_changes(self) -> None:
        git = ["git", "-C", str(self.folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run([*git, "init", "-q"], check=True)
        (self.folder / "bench.py").write_text("pass\n", encoding="utf-8")
        subprocess.run([*git, "add", "bench.py"], check=True)
        subprocess.run([*git, "commit", "-qm", "bench"], check=True)
        (self.folder / "scratch.txt").write_text("notes\n", encoding="utf-8")

        measure(self.folder, "run", "clean", "--runs", 1, "--", *QUICK)
        (self.folder / "bench.py").write_text("pass  # edited\n", encoding="utf-8")
        measure(self.folder, "run", "edited", "--runs", 1, "--", *QUICK)

        self.assertFalse(self.record("clean")["environment"]["git"]["dirty"])
        self.assertTrue(self.record("edited")["environment"]["git"]["dirty"])

    def test_a_linked_folder_above_the_output_is_refused(self) -> None:
        elsewhere = self.folder / "elsewhere"
        elsewhere.mkdir()
        (self.folder / "out").symlink_to(elsewhere)

        done = measure(self.folder, "run", "x", "--dir", "out/timings", "--runs", 1, "--", *QUICK)

        self.assertIn("symbolic link", done.stderr)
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
