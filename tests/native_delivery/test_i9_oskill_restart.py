"""I9 OS-kill/restart leg: SIGKILL a running paper session, restart, prove integrity.

Label: complements ``SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION`` (stage 5).
The stage-5 harness proved an *in-process* fault halt at virtual T+3h; this
leg adds the real OS-level fault I9 test 3 requires: a child process running
the same production owner application (supervisor lock, scheduler,
``PaperRuntime``, RiskKernel/OMS, local simulated paper venue) is killed
with SIGKILL to its process group mid-run, after durable checkpoints exist.
A second child process then restarts against the same SQLite ledger and
state dir. Assertions are deterministic:

- the killed process died by SIGKILL (returncode ``-9``), killed only after
  its pgid and ``/proc`` cmdline proved it is our spawned child;
- no ``session_ended`` was fabricated for the killed session, and restart
  classification is ``crash_recovery`` with recovery mode ``recovery``;
- the ledger is append-only across the kill: every pre-kill event is an
  exact prefix (id, type, idempotency key, payload hash) of the post-restart
  ledger in every namespace, with zero duplicate idempotency keys, event
  ids, order ids, or fill ids;
- every ``session_checkpoint`` hash (pre-kill and post-restart) recomputes
  from ``SessionCheckpointHash`` over its recorded state, checkpoint cutoffs
  strictly increase with no repeats, and ledger offsets never regress;
- SQLite ``integrity_check`` is ``ok`` and every payload parses (no partial
  writes): in-flight work at kill time is either durably recorded or absent;
- the restarted session runs to a clean, reconciled stop.

Synthetic/simulator venue only: no credentials, no network. Child processes
are spawned with the CPU-only serial environment used for this leg.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from advisorai.ledger import LedgerNamespace, SqliteLedgers
from advisorai.session.supervisor import SessionCheckpointHash

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "run_i9_oskill_child.py"
LOCK_IDENTITY = "i9-oskill"
FIRST_DELAY_SECONDS = 1.0
RESTART_DELAY_SECONDS = 0.25
KILL_AFTER_CHECKPOINTS = 3
POLL_TIMEOUT_SECONDS = 45.0
RESTART_TIMEOUT_SECONDS = 45.0
WALL_LIMIT_SECONDS = 55.0

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("win") or not hasattr(signal, "SIGKILL"),
    reason="OS-kill leg requires POSIX SIGKILL/process groups",
)


def _payload_sha256(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _snapshot(db_path: Path) -> dict:
    """Full ordered ledger snapshot: events, checkpoints, sessions, orders."""
    ledgers = SqliteLedgers(db_path)
    events: dict[str, list[dict]] = {}
    for namespace in LedgerNamespace:
        events[namespace.value] = [
            {
                "event_id": str(event.event_id),
                "event_type": event.event_type,
                "idempotency_key": event.idempotency_key,
                "payload_sha256": _payload_sha256(event.payload),
            }
            for event in ledgers.events(namespace)
        ]
    mission = ledgers.events(LedgerNamespace.MISSION)
    starts: dict[str, dict] = {}
    ends: dict[str, dict] = {}
    recoveries: dict[str, dict] = {}
    checkpoints: list[dict] = []
    for event in mission:
        payload = event.payload
        if event.event_type == "session_started" and isinstance(payload.get("start"), dict):
            start = payload["start"]
            starts[str(start["session_id"])] = {
                "code_hash": start["code_hash"],
                "config_hash": start["config_hash"],
                "recovery_classification": start.get("recovery_classification"),
            }
        elif event.event_type == "session_ended" and isinstance(payload.get("end"), dict):
            end = payload["end"]
            ends[str(end["session_id"])] = {
                "outcome": end["outcome"],
                "reconciliation_state": end["reconciliation_state"],
                "leases_released": end["leases_released"],
                "open_orders": list(end["open_orders"]),
            }
        elif event.event_type == "recovery_recorded" and isinstance(payload.get("recovery"), dict):
            recovery = payload["recovery"]
            recoveries[str(recovery["session_id"])] = {
                "recovery_mode": recovery["recovery_mode"],
                "prior_session_id": (
                    str(recovery["prior_session_id"]) if recovery.get("prior_session_id") else None
                ),
            }
        elif event.event_type == "session_checkpoint" and isinstance(
            payload.get("checkpoint"), dict
        ):
            checkpoint = payload["checkpoint"]
            checkpoints.append(
                {
                    "session_id": str(checkpoint["session_id"]),
                    "checkpoint_hash": checkpoint["checkpoint_hash"],
                    "ledger_offsets": dict(checkpoint["ledger_offsets"]),
                    "watermarks": dict(checkpoint["watermarks"]),
                    "cutoff": checkpoint["watermarks"].get("local-paper-fixture/BTC-USD-1h"),
                    "artifact_ids": [str(item) for item in checkpoint["artifact_ids"]],
                    "pending_work": list(checkpoint["pending_work"]),
                }
            )
    # One id per order *creation*: later lifecycle events (risk_approved,
    # routed, filled, reconciled...) legitimately repeat the same order id.
    order_ids: list[str] = []
    for event in ledgers.events(LedgerNamespace.ORDER):
        if event.event_type != "order_created":
            continue
        artifact = event.payload.get("artifact")
        if isinstance(artifact, dict) and artifact.get("artifact_id"):
            order_ids.append(str(artifact["artifact_id"]))
        elif event.payload.get("artifact_id"):
            order_ids.append(str(event.payload["artifact_id"]))
    fill_ids: list[str] = []
    for event in ledgers.events(LedgerNamespace.VENUE):
        fill = event.payload.get("fill")
        if event.event_type == "paper_fill_recorded" and isinstance(fill, dict):
            fill_ids.append(str(fill["venue_fill_id"]))
    return {
        "events": events,
        "starts": starts,
        "ends": ends,
        "recoveries": recoveries,
        "checkpoints": checkpoints,
        "order_ids": order_ids,
        "fill_ids": fill_ids,
    }


def _checkpoint_hash_valid(snapshot: dict, checkpoint: dict) -> bool:
    start = snapshot["starts"].get(checkpoint["session_id"])
    if start is None:
        return False
    expected = SessionCheckpointHash.compute(
        session_id=checkpoint["session_id"],  # type: ignore[arg-type]
        ledger_offsets=checkpoint["ledger_offsets"],
        artifact_ids=tuple(checkpoint["artifact_ids"]),  # type: ignore[arg-type]
        watermarks=checkpoint["watermarks"],
        pending_work=tuple(checkpoint["pending_work"]),
        code_hash=start["code_hash"],
        config_hash=start["config_hash"],
    )
    return expected == checkpoint["checkpoint_hash"]


def _environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(ROOT / "src"), str(ROOT), environment.get("PYTHONPATH", "")) if item
    )
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    # CPU-only serial environment for the child leg.
    environment["CUDA_VISIBLE_DEVICES"] = ""
    environment["OMP_NUM_THREADS"] = "1"
    environment["MKL_NUM_THREADS"] = "1"
    environment["OPENBLAS_NUM_THREADS"] = "1"
    return environment


def _child_command(db_path: Path, state_dir: Path, *, delay: float, reason: str) -> list[str]:
    return [
        sys.executable,
        str(SCRIPT),
        "--db",
        str(db_path),
        "--state-dir",
        str(state_dir),
        "--lock-identity",
        LOCK_IDENTITY,
        "--cycle-delay-seconds",
        str(delay),
        "--reason",
        reason,
    ]


def _checkpoint_count(db_path: Path) -> int:
    if not db_path.exists():
        return 0
    try:
        ledgers = SqliteLedgers(db_path)
        return sum(
            1
            for event in ledgers.events(LedgerNamespace.MISSION)
            if event.event_type == "session_checkpoint"
        )
    except (sqlite3.Error, OSError):
        return 0


def _verify_child_identity(proc: subprocess.Popen[bytes]) -> dict:
    """Prove the kill target is our own spawned child before signalling it."""
    pgid = os.getpgid(proc.pid)
    cmdline_path = Path(f"/proc/{proc.pid}/cmdline")
    cmdline_verified = False
    if cmdline_path.exists():
        cmdline_verified = b"run_i9_oskill_child" in cmdline_path.read_bytes()
    return {
        "pgid_is_child_pid": pgid == proc.pid,
        "cmdline_verified": cmdline_verified,
    }


def _kill_process_group(proc: subprocess.Popen[bytes]) -> int:
    evidence = _verify_child_identity(proc)
    assert evidence["pgid_is_child_pid"], "child must lead its own process group"
    assert evidence["cmdline_verified"], "kill target cmdline must name the child script"
    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    return int(proc.wait(timeout=10))


def _run_leg(work: Path) -> dict:
    """Spawn child, SIGKILL it mid-run, restart it, return both snapshots."""
    work.mkdir(parents=True, exist_ok=True)
    db_path = work / "oskill.sqlite3"
    state_dir = work / "state"
    started = time.monotonic()

    first_log = open(work / "first.log", "wb")  # noqa: SIM115 - kept open for the child
    first = subprocess.Popen(
        _child_command(db_path, state_dir, delay=FIRST_DELAY_SECONDS, reason="i9-oskill-first"),
        cwd=ROOT,
        env=_environment(),
        stdout=first_log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    identity_evidence: dict = {}
    try:
        deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
        while _checkpoint_count(db_path) < KILL_AFTER_CHECKPOINTS:
            if first.poll() is not None:
                raise AssertionError(
                    f"child exited {first.returncode} before {KILL_AFTER_CHECKPOINTS} "
                    f"checkpoints; log:\n{(work / 'first.log').read_text(errors='replace')}"
                )
            assert time.monotonic() < deadline, "timed out waiting for durable checkpoints"
            time.sleep(0.05)
        identity_evidence = _verify_child_identity(first)
        kill_started = time.monotonic()
        kill_returncode = _kill_process_group(first)
        kill_wall = time.monotonic() - kill_started
    finally:
        first_log.close()
        if first.poll() is None:  # never leak the child on an assertion path
            os.killpg(os.getpgid(first.pid), signal.SIGKILL)
            first.wait(timeout=10)
    assert kill_returncode == -signal.SIGKILL

    pre_kill = _snapshot(db_path)
    pre_wall = time.monotonic() - started

    restart_started = time.monotonic()
    restart_log_path = work / "restart.log"
    with open(restart_log_path, "wb") as restart_log:
        restart = subprocess.Popen(
            _child_command(
                db_path, state_dir, delay=RESTART_DELAY_SECONDS, reason="i9-oskill-restart"
            ),
            cwd=ROOT,
            env=_environment(),
            stdout=restart_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            restart_returncode = int(restart.wait(timeout=RESTART_TIMEOUT_SECONDS))
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(restart.pid), signal.SIGKILL)
            restart.wait(timeout=10)
            raise AssertionError("restarted child did not finish inside the timeout") from None
    restart_wall = time.monotonic() - restart_started
    restart_log = restart_log_path.read_text(errors="replace")

    post = _snapshot(db_path)
    with sqlite3.connect(db_path) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]

    return {
        "pre_kill": pre_kill,
        "post_restart": post,
        "kill_returncode": kill_returncode,
        "restart_returncode": restart_returncode,
        "restart_log": restart_log,
        "identity": identity_evidence,
        "integrity_check": integrity,
        "timings": {
            "to_kill_seconds": round(pre_wall, 3),
            "kill_wait_seconds": round(kill_wall, 3),
            "restart_seconds": round(restart_wall, 3),
            "total_seconds": round(time.monotonic() - started, 3),
        },
    }


def _assert_leg_integrity(result: dict) -> dict:
    """Deterministic no-duplicate / integrity assertions over one leg result."""
    pre = result["pre_kill"]
    post = result["post_restart"]

    assert result["kill_returncode"] == -signal.SIGKILL
    assert result["restart_returncode"] == 0, result["restart_log"]
    assert result["identity"] == {"pgid_is_child_pid": True, "cmdline_verified": True}
    assert result["integrity_check"] == "ok"
    assert result["timings"]["total_seconds"] < WALL_LIMIT_SECONDS

    # Exactly one session started pre-kill, and it was never ended (unclean death).
    assert len(pre["starts"]) == 1
    (killed_session_id, killed_start) = next(iter(pre["starts"].items()))
    assert killed_start["recovery_classification"] == "first_start"
    assert killed_session_id not in pre["ends"]
    assert pre["ends"] == {}

    # Restart classified the unmatched start as a crash and recovered.
    assert "classification=crash_recovery" in result["restart_log"]
    assert "recovery_mode=recovery" in result["restart_log"]
    assert "outcome=clean" in result["restart_log"]
    restart_sessions = [sid for sid in post["starts"] if sid != killed_session_id]
    assert len(restart_sessions) == 1
    restart_session_id = restart_sessions[0]
    assert post["starts"][restart_session_id]["recovery_classification"] == "crash_recovery"
    recovery = post["recoveries"][restart_session_id]
    assert recovery["recovery_mode"] == "recovery"
    assert recovery["prior_session_id"] == killed_session_id
    # The killed session still has no fabricated end record after restart.
    assert killed_session_id not in post["ends"]
    restart_end = post["ends"][restart_session_id]
    assert restart_end["outcome"] == "clean"
    assert restart_end["reconciliation_state"] == "reconciled"
    assert restart_end["leases_released"] is True
    assert restart_end["open_orders"] == []

    # Append-only across the kill: pre-kill events are an exact prefix of post.
    for namespace, pre_events in pre["events"].items():
        post_events = post["events"][namespace]
        assert post_events[: len(pre_events)] == pre_events, namespace
        keys = [event["idempotency_key"] for event in post_events]
        assert len(keys) == len(set(keys)), f"duplicate idempotency key in {namespace}"
        ids = [event["event_id"] for event in post_events]
        assert len(ids) == len(set(ids)), f"duplicate event id in {namespace}"

    # No duplicate orders or fills; everything pre-kill survives restart.
    assert len(post["order_ids"]) == len(set(post["order_ids"]))
    assert set(pre["order_ids"]) <= set(post["order_ids"])
    assert len(post["fill_ids"]) == len(set(post["fill_ids"]))
    assert set(pre["fill_ids"]) <= set(post["fill_ids"])

    # Checkpoint hashes all recompute; cutoffs strictly increase, never repeat;
    # ledger offsets never regress along the checkpoint sequence.
    pre_checkpoints = pre["checkpoints"]
    post_checkpoints = post["checkpoints"]
    assert len(pre_checkpoints) >= KILL_AFTER_CHECKPOINTS
    assert post_checkpoints[: len(pre_checkpoints)] == pre_checkpoints
    assert len(post_checkpoints) > len(pre_checkpoints)
    for snapshot, checkpoints in ((pre, pre_checkpoints), (post, post_checkpoints)):
        assert all(_checkpoint_hash_valid(snapshot, cp) for cp in checkpoints)
    cutoffs = [datetime.fromisoformat(cp["cutoff"]) for cp in post_checkpoints]
    assert all(later > earlier for earlier, later in zip(cutoffs, cutoffs[1:], strict=False))
    assert len(cutoffs) == len(set(cutoffs))
    for namespace in LedgerNamespace:
        offsets = [cp["ledger_offsets"][namespace.value] for cp in post_checkpoints]
        assert all(
            later >= earlier for earlier, later in zip(offsets, offsets[1:], strict=False)
        ), namespace
    # Restart checkpoints belong only to the restarted session.
    new_checkpoints = post_checkpoints[len(pre_checkpoints) :]
    assert new_checkpoints
    assert {cp["session_id"] for cp in new_checkpoints} == {restart_session_id}

    return {"killed_session_id": killed_session_id, "restart_session_id": restart_session_id}


def test_i9_oskill_sigkill_restart_no_duplicates_and_integrity(tmp_path: Path) -> None:
    """SIGKILL mid-run -> restart: zero duplicates, hashes and offsets hold."""
    result = _run_leg(tmp_path / "leg")
    _assert_leg_integrity(result)
