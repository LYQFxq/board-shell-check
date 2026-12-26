"""Single-worker, latest-request-wins execution for disposable UI previews."""
from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Any, Callable


@dataclass(frozen=True)
class PreviewResult:
    token: int
    key: Any
    value: Any = None
    error: Exception | None = None


@dataclass
class _Task:
    token: int
    key: Any
    payload: Any
    cancelled: threading.Event


class LatestPreviewRenderer:
    """Run CPU-heavy preview work away from Tk, retaining only the newest job.

    The render function receives ``(payload, cancelled_event)`` and must not
    call Tk. UI code polls :meth:`poll` on its own event loop and creates Tk
    images/widgets there. A running task can cooperate by checking its event;
    even a non-cooperative task cannot publish after it has been superseded.
    """

    def __init__(self, render: Callable[[Any, threading.Event], Any]):
        self._render = render
        self._condition = threading.Condition()
        self._pending: _Task | None = None
        self._active_cancel: threading.Event | None = None
        self._result: PreviewResult | None = None
        self._token = 0
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name="STL-preview-render", daemon=True
        )
        self._thread.start()

    def submit(self, key: Any, payload: Any) -> int:
        with self._condition:
            if self._closed:
                return self._token
            self._token += 1
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._pending is not None:
                self._pending.cancelled.set()
            self._result = None
            self._pending = _Task(self._token, key, payload, threading.Event())
            self._condition.notify()
            return self._token

    def invalidate(self) -> int:
        """Cancel queued/in-flight work and discard any completed old frame."""
        with self._condition:
            self._token += 1
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._pending is not None:
                self._pending.cancelled.set()
                self._pending = None
            self._result = None
            self._condition.notify()
            return self._token

    def poll(self) -> PreviewResult | None:
        """Return a completed result once; safe to call from the UI thread."""
        with self._condition:
            result, self._result = self._result, None
            if result is None or result.token != self._token or self._closed:
                return None
            return result

    def close(self) -> None:
        """Stop accepting work without blocking the UI while a task unwinds."""
        with self._condition:
            if self._closed:
                return
            self._closed = True
            self._token += 1
            if self._active_cancel is not None:
                self._active_cancel.set()
            if self._pending is not None:
                self._pending.cancelled.set()
                self._pending = None
            self._result = None
            self._condition.notify_all()

    def _run(self) -> None:
        while True:
            with self._condition:
                while self._pending is None and not self._closed:
                    self._condition.wait()
                if self._closed:
                    return
                task, self._pending = self._pending, None
                self._active_cancel = task.cancelled
            try:
                value = self._render(task.payload, task.cancelled)
                result = PreviewResult(task.token, task.key, value)
            except Exception as exc:  # keep worker alive and report on UI poll
                result = PreviewResult(task.token, task.key, error=exc)
            with self._condition:
                if self._active_cancel is task.cancelled:
                    self._active_cancel = None
                if (not self._closed and task.token == self._token
                        and not task.cancelled.is_set()):
                    self._result = result
            # Do not retain a large, closed preview while waiting for the next request.
            del task, result
