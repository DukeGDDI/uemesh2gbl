"""Run child processes without ever hanging: timeout, cancel, kill the whole process tree."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

from .errors import ToolError

IS_WINDOWS = sys.platform == "win32"


@dataclass
class ProcResult:
    returncode: int | None
    timed_out: bool = False
    cancelled: bool = False
    stopped_early: bool = False  # we ended it ourselves after stop_when() stayed true


def kill_tree(proc: subprocess.Popen, grace: float = 3.0) -> None:
    if proc.poll() is not None:
        return
    try:
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=15,
            )
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            deadline = time.monotonic() + grace
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    except Exception:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def run_process(
    cmd: Sequence[str],
    *,
    timeout: float,
    on_line: Callable[[str], None] | None = None,
    cancel: threading.Event | None = None,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    stop_when: Callable[[], bool] | None = None,
    stop_grace: float = 30.0,
    poll: float = 0.1,
) -> ProcResult:
    """Run *cmd*, streaming each output line to *on_line*.

    * ``timeout`` seconds -> the process tree is killed (timed_out=True).
    * ``cancel`` set -> the process tree is killed (cancelled=True).
    * ``stop_when()`` true for ``stop_grace`` seconds while the process is still
      alive -> the tree is killed (stopped_early=True). Used when a script has
      already written its result file but the editor did not exit by itself.
    """
    kwargs: dict = {}
    if IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    try:
        proc = subprocess.Popen(
            list(cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=cwd,
            env=full_env,
            **kwargs,
        )
    except (FileNotFoundError, PermissionError, OSError) as e:
        raise ToolError(f"Could not start {cmd[0]!r}: {e}") from e

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            if on_line:
                try:
                    on_line(line)
                except Exception:
                    pass

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    result = ProcResult(returncode=None)
    start = time.monotonic()
    stop_since: float | None = None
    while proc.poll() is None:
        now = time.monotonic()
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            kill_tree(proc)
            break
        if now - start > timeout:
            result.timed_out = True
            kill_tree(proc)
            break
        if stop_when is not None:
            try:
                ready = stop_when()
            except Exception:
                ready = False
            if ready:
                stop_since = stop_since or now
                if now - stop_since >= stop_grace:
                    result.stopped_early = True
                    kill_tree(proc)
                    break
            else:
                stop_since = None
        time.sleep(poll)
    t.join(timeout=5)
    result.returncode = proc.poll()
    return result
