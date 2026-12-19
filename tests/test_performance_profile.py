"""The profiling script of the performance bundle: it runs the target as a program and reports where time went."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import PERFORMANCE_SCRIPTS

TARGET = """
import sys
from helper import spin

def main():
    data = [0] * 200_000
    print("arguments", sys.argv[1:], spin(200_000), len(data))

if __name__ == "__main__":
    main()
"""
HELPER = "def spin(count):\n    return sum(i * i for i in range(count))\n"


def profile(folder: Path, *args: object) -> subprocess.CompletedProcess:
    command = [sys.executable, str(PERFORMANCE_SCRIPTS / "profile_run.py"), *map(str, args)]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True)


class ProfileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        (self.folder / "app").mkdir()
        (self.folder / "app" / "bench.py").write_text(TARGET, encoding="utf-8")
        (self.folder / "app" / "helper.py").write_text(HELPER, encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_script_runs_as_a_program_and_its_hot_function_is_listed(self) -> None:
        done = profile(self.folder, "--memory", "--out", "profile.md", "app/bench.py", "--size", "3")

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("arguments ['--size', '3']", done.stdout)  # the script's own folder was importable
        self.assertIn("## By own time", done.stdout)
        self.assertRegex(done.stdout, r"app/helper\.py:\d+ (spin|<genexpr>)")
        self.assertIn("Peak traced:", done.stdout)
        self.assertIn("## By cumulative time", (self.folder / "profile.md").read_text(encoding="utf-8"))

    def test_an_existing_report_is_not_replaced_and_a_failing_target_gives_no_profile(self) -> None:
        (self.folder / "profile.md").write_text("keep\n", encoding="utf-8")
        (self.folder / "broken.py").write_text("raise RuntimeError('no')\n", encoding="utf-8")

        kept = profile(self.folder, "--out", "profile.md", "app/bench.py")
        failed = profile(self.folder, "broken.py")

        self.assertIn("give a new file", kept.stderr)
        self.assertEqual((self.folder / "profile.md").read_text(encoding="utf-8"), "keep\n")
        self.assertEqual(failed.returncode, 1)
        self.assertIn("the target failed (RuntimeError)", failed.stderr)
        self.assertNotIn("## By own time", failed.stdout)

    def test_the_report_goes_where_it_was_asked_for_even_if_the_target_changes_folder(self) -> None:
        for name in ("sub", "reports", "other"):
            (self.folder / name).mkdir()
        (self.folder / "sub" / "reports").symlink_to(self.folder / "other")
        (self.folder / "mover.py").write_text("import os\nos.chdir('sub')\n", encoding="utf-8")

        done = profile(self.folder, "--out", "reports/profile.md", "mover.py")

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.folder / "reports" / "profile.md").is_file())
        self.assertEqual(list((self.folder / "other").iterdir()), [])

    def test_a_link_the_target_puts_in_the_way_is_not_written_through(self) -> None:
        (self.folder / "reports").mkdir()
        (self.folder / "other").mkdir()
        swap = "import os\nos.rename('reports', 'moved')\nos.symlink('other', 'reports')\n"
        (self.folder / "swap.py").write_text(swap, encoding="utf-8")

        done = profile(self.folder, "--out", "reports/profile.md", "swap.py")

        self.assertEqual(done.returncode, 1)
        self.assertIn("symbolic link", done.stderr)
        self.assertEqual(list((self.folder / "other").iterdir()), [])

    def test_a_module_is_run_as_python_dash_m_would(self) -> None:
        (self.folder / "app" / "__init__.py").write_text("", encoding="utf-8")
        (self.folder / "app" / "tool.py").write_text("print('module ran as', __name__)\n", encoding="utf-8")

        done = profile(self.folder, "-m", "app.tool")

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("module ran as __main__", done.stdout)


if __name__ == "__main__":
    unittest.main()
