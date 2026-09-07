"""
Background trace delivery.

The core rule of an observability SDK: it must never slow down the
application it is measuring. Every trace is handed to an in-memory queue
and written to the network by a daemon worker thread, so the traced call
returns as soon as the model does.

If the queue is full or ObservIQ is unreachable, traces are dropped and a
warning is logged. Losing telemetry is always preferable to blocking or
crashing the host application.
"""

import atexit
import logging
import queue
import threading
from typing import Optional

import requests

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_SIZE = 1000
DEFAULT_TIMEOUT = 5.0
DEFAULT_FLUSH_TIMEOUT = 3.0

# Shorter budget at interpreter exit — see the atexit registration below.
EXIT_FLUSH_TIMEOUT = 1.0


class TraceSender:
    """Queues traces and delivers them from a background worker thread."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        timeout: float = DEFAULT_TIMEOUT,
        queue_size: int = DEFAULT_QUEUE_SIZE,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

        self._queue: "queue.Queue" = queue.Queue(maxsize=queue_size)
        self._worker: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._session: Optional[requests.Session] = None
        self._dropped = 0

        # Give queued traces a brief chance to land at exit, but keep it
        # short: a process shutting down should not wait on a backend
        # that may be unreachable.
        atexit.register(self.flush, EXIT_FLUSH_TIMEOUT)

    # ────────────────────────────────
    # Public API
    # ────────────────────────────────

    def send(self, trace_data: dict) -> bool:
        """
        Queue a trace for delivery. Never blocks, never raises.

        Returns True if the trace was queued, False if it was dropped
        because the queue was full.
        """
        self._ensure_worker()

        try:
            self._queue.put_nowait(trace_data)
            return True
        except queue.Full:
            self._dropped += 1
            # Only warn on the first drop and then every 100th, so a
            # sustained outage cannot flood the host application's logs.
            if self._dropped == 1 or self._dropped % 100 == 0:
                logger.warning(
                    "ObservIQ: trace queue full, dropped %d trace(s)",
                    self._dropped,
                )
            return False

    def flush(self, timeout: float = DEFAULT_FLUSH_TIMEOUT) -> bool:
        """
        Block until queued traces are delivered, or until timeout.

        Called automatically at interpreter exit. Useful in tests and in
        short-lived processes (scripts, serverless handlers) that would
        otherwise exit before the worker drains the queue.

        Returns True if the queue drained within the timeout.
        """
        worker = self._worker
        if worker is None or not worker.is_alive():
            return True

        drained = threading.Event()

        # Queue.join() has no timeout, so wait on it from a throwaway
        # thread and give up on the Event instead.
        threading.Thread(
            target=lambda: (self._queue.join(), drained.set()),
            name="observiq-flush",
            daemon=True,
        ).start()

        if not drained.wait(timeout):
            # qsize() excludes the trace currently in flight, so report the
            # queue depth and the in-flight one separately rather than
            # printing a confusing "~0 pending".
            logger.warning(
                "ObservIQ: flush timed out after %.1fs — %d queued, 1 in flight",
                timeout,
                self._queue.qsize(),
            )
            return False

        return True

    @property
    def dropped_count(self) -> int:
        """Number of traces dropped due to a full queue."""
        return self._dropped

    # ────────────────────────────────
    # Internals
    # ────────────────────────────────

    def _ensure_worker(self) -> None:
        """
        Start the worker thread on first use.

        Started lazily rather than in __init__ so that merely constructing
        an ObservIQ client (at import time, in a test, in a forked worker)
        does not spawn a thread that is never used.
        """
        if self._worker is not None and self._worker.is_alive():
            return

        with self._lock:
            # Re-check inside the lock — another thread may have won the race.
            if self._worker is not None and self._worker.is_alive():
                return

            self._worker = threading.Thread(
                target=self._run,
                name="observiq-sender",
                daemon=True,
            )
            self._worker.start()

    def _build_session(self) -> requests.Session:
        session = requests.Session()
        session.headers.update({
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "observiq-sdk-python",
        })
        return session

    def _run(self) -> None:
        """Worker loop. Owns the requests.Session for connection reuse."""
        self._session = self._build_session()

        while True:
            item = self._queue.get()
            try:
                self._deliver(item)
            finally:
                self._queue.task_done()

    def _deliver(self, trace_data: dict) -> None:
        """POST one trace. Swallows every exception by design."""
        try:
            response = self._session.post(
                f"{self.base_url}/traces",
                json=trace_data,
                timeout=self.timeout,
            )
            if response.status_code >= 400:
                logger.warning(
                    "ObservIQ: trace rejected (HTTP %d) — %s",
                    response.status_code,
                    response.text[:200],
                )
            else:
                logger.debug("ObservIQ: trace delivered")

        except requests.exceptions.Timeout:
            logger.warning("ObservIQ: trace delivery timed out after %.1fs", self.timeout)
        except requests.exceptions.ConnectionError:
            logger.warning("ObservIQ: could not connect to %s", self.base_url)
        except Exception as exc:  # noqa: BLE001 — never let telemetry break the host app
            logger.warning("ObservIQ: unexpected delivery error — %s", exc)
