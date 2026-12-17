"""The proof bundle's scripts, run against a stand-in for lake: setting up stores, checking and approving claims."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import PROOF_SCRIPTS, ROOT

CLAIM = """import Mathlib.Data.Real.Basic

def f (x : Nat) : Nat := x + 0
def g (x : Nat) : Nat := x
def Claim : Prop := ∀ x, f x = g x
-- END CLAIM

theorem claim : Claim := by
  intro x
  rfl
"""


class ProofToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        tools = self.root / "bin"
        tools.mkdir()
        lake = tools / "lake"
        lake.write_text(f'#!/bin/sh\nexec {sys.executable} {ROOT / "tests" / "fake_lake.py"} "$@"\n')
        lake.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        self.env.update(
            PATH=f"{tools}:{os.environ['PATH']}", HOME=str(self.root), CLAUDE_PROOF_STORE=str(self.root / "store")
        )
        self.project = self.root / "project"
        self.project.mkdir()

    def tearDown(self) -> None:
        for path in self.root.rglob("*"):  # stores are read-only
            if not path.is_symlink():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
        self.tmp.cleanup()

    def run_script(self, script: str, *args: object, inside: bool = False) -> subprocess.CompletedProcess:
        env = {**self.env, "CLAUDECODE": "1"} if inside else self.env
        command = [sys.executable, "-I", str(PROOF_SCRIPTS / script), *map(str, args)]
        return subprocess.run(command, cwd=self.project, env=env, capture_output=True, text=True)

    def proofs(self) -> Path:
        self.assertEqual(self.run_script("lean_store.py", "create").returncode, 0)
        self.assertEqual(self.run_script("lean_store.py", "init").returncode, 0)
        return self.project / "proofs"

    def test_a_store_is_made_outside_claude_code_and_left_read_only(self) -> None:
        refused = self.run_script("lean_store.py", "create", inside=True)
        self.assertIn("your own terminal", refused.stderr)

        done = self.run_script("lean_store.py", "create")

        self.assertEqual(done.returncode, 0, done.stderr)
        store = self.root / "store" / "mathlib-0123456789ab"
        modes = [path.stat().st_mode for path in [store, *store.rglob("*")] if not path.is_symlink()]
        self.assertFalse(any(mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) for mode in modes))
        again = self.run_script("lean_store.py", "create")
        self.assertIn("already holds this Mathlib", again.stdout)
        self.assertEqual([path.name for path in (self.root / "store").iterdir()], [store.name])

    def test_a_project_links_to_the_store_its_manifest_pins(self) -> None:
        proofs = self.proofs()

        packages = proofs / ".lake/packages"
        self.assertTrue(packages.is_symlink())
        self.assertEqual(packages.resolve(), (self.root / "store/mathlib-0123456789ab/.lake/packages").resolve())
        self.assertTrue((proofs / "lake-manifest.json").is_file())
        self.assertIn("already points", self.run_script("lean_store.py", "link").stdout)
        self.assertIn("not empty", self.run_script("lean_store.py", "init").stderr)

    def test_linking_refuses_a_packages_folder_or_another_lean_version(self) -> None:
        proofs = self.proofs()
        (proofs / ".lake/packages").unlink()
        (proofs / ".lake/packages").mkdir()
        self.assertIn("move it aside", self.run_script("lean_store.py", "link").stderr)

        (proofs / ".lake/packages").rmdir()
        (proofs / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
        self.assertIn("does not match", self.run_script("lean_store.py", "link").stderr)

    def check(self, text: str) -> subprocess.CompletedProcess:
        (self.proofs_dir / "Equal.lean").write_text(text, encoding="utf-8")
        return self.run_script("proof_check.py", "check", "proofs/Equal.lean", inside=True)

    def test_a_proof_is_approved_only_after_the_user_locks_its_claim(self) -> None:
        self.proofs_dir = self.proofs()
        unapproved = self.check(CLAIM)
        self.assertEqual(unapproved.returncode, 2, unapproved.stdout + unapproved.stderr)
        self.assertIn("proof: proved", unapproved.stdout)
        self.assertIn("claim: not approved", unapproved.stdout)

        refused = self.run_script("proof_check.py", "lock", "proofs/Equal.lean", inside=True)
        self.assertIn("your own terminal", refused.stderr)
        self.assertEqual(self.run_script("proof_check.py", "lock", "proofs/Equal.lean").returncode, 0)
        self.assertEqual(self.check(CLAIM.replace("rfl", "simp [f, g]")).returncode, 0)

        changed = self.check(CLAIM.replace("x + 0", "0 + x"))
        self.assertEqual(changed.returncode, 2)
        self.assertIn("claim: changed since approval", changed.stdout)
        self.assertIn("needs --revise", self.run_script("proof_check.py", "lock", "proofs/Equal.lean").stderr)
        self.assertIn("revision 1", self.run_script("proof_check.py", "lock", "proofs/Equal.lean", "--revise").stdout)

    def test_shortcuts_extra_axioms_and_errors_are_not_proofs(self) -> None:
        self.proofs_dir = self.proofs()
        cases = [
            (CLAIM.replace("  rfl", "  sorry"), "the file uses 'sorry'"),
            (CLAIM + "axiom cheat : False\n", "the file uses 'axiom'"),
            (
                CLAIM + "-- FAKE-OUT: 'claim' depends on axioms: [propext, sorryAx]\n-- FAKE-NO-AXIOMS\n",
                "axiom sorryAx",
            ),
            (CLAIM + "-- FAKE-NO-AXIOMS\n", "did not report the axioms"),
            (CLAIM + "-- FAKE-OUT: Equal.lean:9:2: error: unsolved goals\n-- FAKE-EXIT: 1\n", "Lean reported errors"),
        ]
        for text, reason in cases:
            with self.subTest(reason=reason):
                done = self.check(text)
                self.assertEqual(done.returncode, 1)
                self.assertIn("proof: NOT proved", done.stdout)
                self.assertIn(reason, done.stdout)

        commented = self.check(CLAIM + "-- a sorry in a comment\n/- and /- nested -/ axiom -/\n")
        self.assertIn("proof: proved", commented.stdout)

    def test_a_file_without_a_claim_is_refused(self) -> None:
        self.proofs_dir = self.proofs()
        for text, message in ((CLAIM.replace("-- END CLAIM\n", ""), "exactly one line"),
                              (CLAIM.replace("def Claim", "def Other"), "def Claim : Prop")):  # fmt: skip
            with self.subTest(message=message):
                self.assertIn(message, self.check(text).stderr)


if __name__ == "__main__":
    unittest.main()
