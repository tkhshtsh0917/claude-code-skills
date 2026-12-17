"""Shared paths for the tests, and a way to import the tools and the bundles' scripts."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
BUNDLES = ROOT / "bundles"
EVALUATION_SCRIPTS = BUNDLES / "evaluation" / "skills" / "evaluation-design" / "scripts"


def importable(directory: Path) -> None:
    """Let the tests import modules from ``directory``."""
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))


PERFORMANCE_SCRIPTS = BUNDLES / "performance" / "skills" / "performance-analysis" / "scripts"
PROOF_SCRIPTS = BUNDLES / "proof" / "skills" / "equivalence-proof" / "scripts"
