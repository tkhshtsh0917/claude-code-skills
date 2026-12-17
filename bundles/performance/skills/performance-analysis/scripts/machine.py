"""The machine and the code a measurement ran on, as far as the standard tools can tell (see ``measure.py``)."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any

from timing_files import TimingError, refuse_links

_VERSIONS = "import importlib.metadata as m, json, sys; print(json.dumps({n: m.version(n) for n in sys.argv[1:]}))"


def environment(python: str, packages: list[str], directory: Path) -> dict[str, Any]:
    """The machine and the code a measurement ran on, as far as the standard tools can tell."""
    identity = machine_id(directory)
    return {
        "machine_id": identity,
        "tmpdir_id": hashlib.sha256((identity + os.environ.get("TMPDIR", "")).encode()).hexdigest()[:12],
        "platform": platform.platform(),
        "cpu": _cpu(),
        "cpus": os.cpu_count(),
        "gpu": _gpus(),
        "git": _git(),
        "packages": _packages(python, packages),
    }


def machine_id(directory: Path) -> str:
    """A random name for this machine, kept in ``directory/.machine-id``; nothing derived from the host.

    Timing files compared with each other must come from the same folder, which is how the
    comparison knows they come from the same machine.
    """
    path = directory / ".machine-id"
    refuse_links(path)
    if not path.exists():
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, "x", encoding="utf-8") as handle:
                handle.write(secrets.token_hex(8) + "\n")
        except FileExistsError:
            pass
    return path.read_text(encoding="utf-8").strip()


def _gpus() -> list[str]:
    """NVIDIA GPUs with their driver, or on macOS the built-in GPU with its core count."""
    if sys.platform != "darwin":
        return _lines(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"])
    try:
        found = json.loads("\n".join(_lines(["system_profiler", "-json", "SPDisplaysDataType"])) or "{}")
    except ValueError:
        return []
    return mac_gpus(found)


def mac_gpus(report: dict[str, Any]) -> list[str]:
    """The GPUs in ``system_profiler -json SPDisplaysDataType`` output: model and core count only.

    The report also lists displays with serial numbers; none of that is kept.
    """
    gpus = []
    for entry in report.get("SPDisplaysDataType", []):
        if isinstance(entry, dict) and entry.get("sppci_device_type") == "spdisplays_gpu":
            cores = entry.get("sppci_cores")
            gpus.append(f"{entry.get('sppci_model', 'unknown')}" + (f", {cores} GPU cores" if cores else ""))
    return gpus


def _cpu() -> str:
    if sys.platform == "darwin":
        return (_lines(["sysctl", "-n", "machdep.cpu.brand_string"]) or [platform.machine()])[0]
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return platform.processor() or platform.machine()
    names = [line.split(":", 1)[1].strip() for line in text.splitlines() if line.startswith("model name")]
    return names[0] if names else platform.machine()


def _git() -> dict[str, Any] | None:
    """The commit and whether the tree had uncommitted changes; None outside a git checkout."""
    commit = _lines(["git", "rev-parse", "HEAD"])
    if not commit:
        return None
    return {"commit": commit[0], "dirty": bool(_lines(["git", "status", "--porcelain", "--untracked-files=no"]))}


def _packages(python: str, packages: list[str]) -> dict[str, str]:
    """Versions of ``packages`` as the interpreter ``python`` sees them."""
    if not packages:
        return {}
    try:
        done = subprocess.run([python, "-I", "-c", _VERSIONS, *packages], capture_output=True, text=True, timeout=60)
        return dict(json.loads(done.stdout))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise TimingError(f"{python} could not report the versions of {', '.join(packages)}") from None


def _lines(command: list[str]) -> list[str]:
    """The output lines of a helper command, or nothing when it is missing or fails."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in done.stdout.splitlines() if line.strip()] if done.returncode == 0 else []
