"""Injectable clocks for the supervised paper owner session.

The default :class:`RealSessionClock` is wall-clock time. A
:class:`VirtualSessionClock` is a deterministic fake clock for rehearsal:
time moves only when the scheduler advances one cadence step, so a
virtual 8-hour session completes in seconds of real time. Virtual time
drives session cutoffs and the runtime deadline only; ledger audit
timestamps recorded elsewhere remain real wall-clock time, and a virtual
run is never evidence of a real-duration session.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Protocol


class SessionClock(Protocol):
    """Clock seam consumed by :class:`PaperOwnerApplication`."""

    is_virtual: bool

    def utcnow(self) -> datetime: ...

    def monotonic(self) -> float: ...

    def wait(self, stop: threading.Event, timeout: float) -> bool:
        """Block until ``stop`` is set or ``timeout`` elapses; True if set."""
        ...


class RealSessionClock:
    """Wall-clock session time (the production default)."""

    is_virtual = False

    def utcnow(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    def wait(self, stop: threading.Event, timeout: float) -> bool:
        return stop.wait(timeout)


class VirtualSessionClock:
    """Fake session time that advances one cadence step at a time.

    ``advance`` is called by the owner scheduler when it computes the
    next cutoff; ``wait`` never sleeps. The start instant should be
    cadence-aligned (the owner uses it verbatim as the first cutoff).
    """

    is_virtual = True

    def __init__(self, start: datetime, step: timedelta = timedelta(hours=1)) -> None:
        if start.tzinfo is None or start.utcoffset() is None:
            raise ValueError("virtual session clock start must include a timezone")
        if step <= timedelta(0):
            raise ValueError("virtual session clock step must be positive")
        self._now = start.astimezone(UTC)
        self._step = step
        self._elapsed_seconds = 0.0
        self._lock = threading.Lock()

    @property
    def step(self) -> timedelta:
        return self._step

    def utcnow(self) -> datetime:
        with self._lock:
            return self._now

    def monotonic(self) -> float:
        """Virtual seconds elapsed since the session start."""
        with self._lock:
            return self._elapsed_seconds

    def advance(self) -> datetime:
        """Move virtual time one step forward and return the new instant."""
        with self._lock:
            self._now += self._step
            self._elapsed_seconds += self._step.total_seconds()
            return self._now

    def wait(self, stop: threading.Event, timeout: float) -> bool:
        del timeout  # virtual waits never sleep; cadence drives time
        return stop.is_set()


__all__ = ["RealSessionClock", "SessionClock", "VirtualSessionClock"]
