import threading
import time
from collections import deque
from datetime import datetime, timezone


class VirtualCycleManager:
    def __init__(self):
        self._lock = threading.RLock()
        self._cycle_id = None
        self._started_at = None
        self._started_clock = None
        self._started_wall = None
        self._suppressed_intervals = deque(maxlen=32)

    def start(self, cycle_id):
        with self._lock:
            if self._cycle_id is not None:
                raise RuntimeError("A virtual sorting cycle is already active")
            self._cycle_id = cycle_id
            self._started_at = datetime.now(timezone.utc)
            self._started_clock = time.perf_counter()
            self._started_wall = time.time()
            return self._started_at

    def is_active(self):
        with self._lock:
            return self._cycle_id is not None

    def run_if_inactive(self, callback, scan_timestamp=None):
        with self._lock:
            if self._cycle_id is not None and (
                scan_timestamp is None or scan_timestamp >= self._started_wall
            ):
                return False
            if scan_timestamp is not None and any(
                start <= scan_timestamp <= end
                for start, end in self._suppressed_intervals
            ):
                return False
            callback()
            return True

    def snapshot(self, cycle_id):
        with self._lock:
            if self._cycle_id != cycle_id:
                raise RuntimeError("Virtual sorting cycle is not active")
            return (
                self._started_at,
                int((time.perf_counter() - self._started_clock) * 1000),
            )

    def finish(self, cycle_id):
        with self._lock:
            if self._cycle_id != cycle_id:
                raise RuntimeError("Virtual sorting cycle is not active")
            result = (
                self._started_at,
                datetime.now(timezone.utc),
                int((time.perf_counter() - self._started_clock) * 1000),
            )
            self._suppressed_intervals.append((self._started_wall, time.time()))
            self._cycle_id = None
            self._started_at = None
            self._started_clock = None
            self._started_wall = None
            return result

    def abort(self, cycle_id=None):
        with self._lock:
            if cycle_id is not None and self._cycle_id != cycle_id:
                return False
            if self._cycle_id is None:
                return False
            self._suppressed_intervals.append((self._started_wall, time.time()))
            self._cycle_id = None
            self._started_at = None
            self._started_clock = None
            self._started_wall = None
            return True
