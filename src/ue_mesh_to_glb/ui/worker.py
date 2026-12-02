"""Runs core jobs on a background thread so the window never freezes."""
from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QThread, Signal

from ..core.errors import Cancelled, ToolError
from ..core.models import MeshInfo, VerifyResult
from ..core.pipeline import Callbacks


class Worker(QThread):
    log = Signal(str)
    status = Signal(str, str, str)  # asset_path, status, message
    verified = Signal(str, str, str)  # asset_path, "Verified"/"Warning"/"Mismatch", problems and notes
    progress = Signal(int, int)
    result = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, job: Callable[[Callbacks, threading.Event], object], parent=None):
        super().__init__(parent)
        self._job = job
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        cb = Callbacks(
            log=self.log.emit,
            status=lambda m, s, msg: self.status.emit(m.asset_path, s, msg),
            verified=lambda m, v: self.verified.emit(m.asset_path, v.status.value, "\n".join(v.problems + v.notes)),
            progress=lambda d, t: self.progress.emit(d, t),
        )
        try:
            self.result.emit(self._job(cb, self.cancel_event))
        except Cancelled:
            self.cancelled.emit()
        except ToolError as e:
            self.failed.emit(str(e))
        except Exception as e:  # never let a thread die silently
            self.failed.emit(f"Unexpected error: {e!r}")
