"""Run a command once and time it (see ``measure.py``)."""

from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import IO, Any

from timing_files import TimingError

_RSS_UNIT = 1 if sys.platform == "darwin" else 1024  # ru_maxrss is bytes on macOS, kilobytes on Linux


def run_once(command: list[str], timeout: float, reported: bool) -> dict[str, Any]:
    """Run ``command`` to its end and return its seconds and its peak memory.

    Seconds are the wall time of the process, or with ``reported`` what the command printed
    as its last line (``{"seconds": 1.23}``), which lets it leave start-up and loading out.

    Raises:
        TimingError: The command is missing, fails, runs past ``timeout`` or reports no time.
    """
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.perf_counter()
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True
            )
        except OSError as exc:
            raise TimingError(f"cannot start {command[0]!r} ({type(exc).__name__})") from None

        code, usage, timed_out = _wait(process, timeout)
        wall = time.perf_counter() - start

        if timed_out:
            raise TimingError(f"the command ran past the time limit of {timeout:g} s and was stopped")
        if code < 0:
            raise TimingError(f"the command was stopped by signal {-code}")
        if code != 0:
            raise TimingError(f"the command failed with exit code {code}:\n{_tail(err)}")
        seconds = _reported_seconds(out) if reported else wall

    return {"seconds": seconds, "peak_rss_bytes": usage.ru_maxrss * _RSS_UNIT}


def _wait(process: subprocess.Popen, timeout: float) -> tuple[int, Any, bool]:
    """Wait for ``process``; return its exit code, its resource usage and whether the time limit stopped it.

    The command runs in a process group of its own. After ``timeout`` seconds the whole group
    is killed, and after the command ends whatever it left running is killed too, so that no
    process outlives a run and slows the next one.
    """
    fired = threading.Event()

    def stop() -> None:
        fired.set()
        _kill_group(process.pid)

    timer = threading.Timer(timeout, stop)
    timer.start()
    try:
        _, status, usage = os.wait4(process.pid, 0)
        process.returncode = os.waitstatus_to_exitcode(status)
    finally:
        timer.cancel()
        _kill_group(process.pid)  # a group outlives its leader while members remain, so its id is not reused
    return process.returncode, usage, fired.is_set()


def _kill_group(group: int) -> None:
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _reported_seconds(out: IO[bytes]) -> float:
    lines = [line for line in _text(out).splitlines() if line.strip()]
    try:
        seconds = json.loads(lines[-1])["seconds"]
    except (IndexError, ValueError, KeyError, TypeError):
        raise TimingError('the command\'s last output line must be JSON such as {"seconds": 1.23}') from None
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds < math.inf:
        raise TimingError(f"the command reported {seconds!r} seconds; it must be a positive number")
    return float(seconds)


def _tail(stream: IO[bytes], lines: int = 10) -> str:
    return "\n".join(_text(stream).splitlines()[-lines:])


def _text(stream: IO[bytes]) -> str:
    stream.seek(0)
    return stream.read().decode("utf-8", errors="replace")
