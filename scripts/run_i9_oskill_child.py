"""I9 OS-kill child: one slowed virtual-clock paper session (subprocess leg).

This is the process the parent kills with SIGKILL (process-group targeted)
in ``tests/native_delivery/test_i9_oskill_restart.py``. It constructs the
exact stage-5 production owner (``PaperOwnerApplication`` + supervisor lock,
scheduler, ``PaperRuntime``, RiskKernel/OMS, local simulated paper venue,
deterministic local fixture data lane) driven by a
:class:`~advisorai.session.VirtualSessionClock`, except that each virtual
cadence step also sleeps a short real delay so the parent can observe
durable checkpoints and kill the process *mid-run* instead of racing an
already-finished session. The delay changes no virtual time, cutoff, or
ledger content semantics: cutoffs, checkpoints, and hashes are identical
to the in-process stage-5 harness (``SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION``).

A restart is this same command pointed at the same ledger database and
state dir: the supervisor classifies the prior unmatched start as a crash,
releases stale thread leases, reconciles order/account state from the
durable ledger, and resumes at the first cutoff after the last durable
checkpoint. Simulated venue only; no credentials, no network, no venue writes
beyond the local ledger.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow running as ``python scripts/run_i9_oskill_child.py`` from the repo
# root without an installed package (mirrors the PYTHONPATH=src convention
# used by the other I9 runners).
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from advisorai.ledger import SqliteLedgers  # noqa: E402
from advisorai.session import VirtualSessionClock  # noqa: E402
from advisorai.session.application import (  # noqa: E402
    OwnerApplicationConfig,
    PaperOwnerApplication,
)

START = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)
STEP = timedelta(hours=1)
DURATION_HOURS = 8
# Synthetic rehearsal identities, identical to the stage-5 harness.
CODE_HASH = "a" * 64
CONFIG_HASH = "b" * 64


class DelayedVirtualSessionClock(VirtualSessionClock):
    """Virtual cadence clock whose scheduler wait sleeps a real delay.

    ``VirtualSessionClock.wait`` never sleeps, so the scheduler would run
    all virtual cycles in a burst. Sleeping here (on the scheduler thread
    only) stretches wall time without advancing virtual time an extra step:
    the next ``advance`` still happens exactly once per cycle.
    """

    def __init__(self, start: datetime, step: timedelta, delay_seconds: float) -> None:
        super().__init__(start, step)
        self._delay_seconds = delay_seconds

    def wait(self, stop: threading.Event, timeout: float) -> bool:
        del timeout  # the real delay replaces the virtual no-op wait
        return stop.wait(self._delay_seconds)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="SQLite ledger path (durable state)")
    parser.add_argument("--state-dir", required=True, help="session state directory")
    parser.add_argument("--lock-identity", required=True, help="supervisor lock identity")
    parser.add_argument(
        "--cycle-delay-seconds",
        type=float,
        default=0.5,
        help="real seconds the scheduler waits between virtual cycles",
    )
    parser.add_argument(
        "--reason",
        default="i9-oskill-child",
        help="session start reason recorded in the ledger",
    )
    parser.add_argument(
        "--duration-hours",
        type=int,
        default=DURATION_HOURS,
        help="virtual session length in hourly cycles",
    )
    args = parser.parse_args(argv)

    try:  # best effort: the OS-kill leg runs niceness-15 in the harness env
        os.nice(15)
    except (OSError, AttributeError):
        pass

    clock = DelayedVirtualSessionClock(START, STEP, args.cycle_delay_seconds)
    owner = PaperOwnerApplication(
        ledgers=SqliteLedgers(Path(args.db)),
        state_dir=Path(args.state_dir),
        lock_identity=args.lock_identity,
        code_hash=CODE_HASH,
        config_hash=CONFIG_HASH,
        config=OwnerApplicationConfig(
            scenario="qualification",
            interval_seconds=0.1,
            accelerated_clock=True,
            max_runtime_seconds=args.duration_hours * 3600,
        ),
        clock=clock,
    )
    # Marker for the parent: construction done, session run starting.
    print("OSKILL_CHILD_READY", flush=True)
    return owner.run(reason=args.reason)


if __name__ == "__main__":
    raise SystemExit(main())
