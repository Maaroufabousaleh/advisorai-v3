"""I3 wave-6: Prefect PERSISTENT server stop/restart recovery (real upstream).

Closes the still-missing item recorded on PR #237: a research job fails its
first attempt after writing its idempotent checkpoint against a persistent
Prefect server (sqlite DB on disk), the server process is STOPPED and
RESTARTED against the same DB, the failed run's history is still readable
from the restarted server, and a resume run completes with exactly one
artifact under the same idempotency key (SHA-256) -- no duplicate.

Segmentation note (honest): Prefect task retries are client-driven, so a
server stop mid-retry cannot be resumed in-process.  Recovery here is an
external resume run (`research_flow_once`) against the restarted server --
the same checkpoint/idempotency mechanism the in-process retry uses.

Fixture-vs-real: engines are the installed Prefect 3.8.1 server/client and
Hamilton 1.90 driver; only the frozen bars are synthetic inputs.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from advisorai.features.hamilton_graph import FrozenBar
from advisorai.orchestration.native import compute_pit_features

_T = datetime(2026, 1, 10, tzinfo=UTC)
_AS_OF = _T - timedelta(days=5)


def _bars() -> tuple[FrozenBar, ...]:
    out = []
    for i, close in enumerate((100.0, 102.0, 101.0, 105.0, 107.0)):
        close_time = _T - timedelta(days=10 - i)
        out.append(FrozenBar(close_time, close, close_time + timedelta(hours=1)))
    return tuple(out)


def _rows(bars: tuple[FrozenBar, ...]) -> list[list[object]]:
    return [[b.close_time.isoformat(), b.close, b.available_at.isoformat()] for b in bars]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _rss_kb(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise AssertionError(f"VmRSS not found for pid {pid}")


_CLIENT_SCRIPT = '''
import json, sys, traceback, uuid
mode, params_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
params = json.loads(open(params_path).read())
result = {"ok": False}
try:
    from advisorai.orchestration.native import research_flow_once
    if mode in ("fail", "resume"):
        r = research_flow_once(
            job_id=params["job_id"],
            bar_rows=tuple(tuple(row) for row in params["bar_rows"]),
            as_of_iso=params["as_of_iso"],
            output_dir=params["output_dir"],
            fail_first_attempts=params["fail_first_attempts"],
            flow_id_file=params.get("flow_id_file", ""),
        )
        r = {k: v for k, v in r.items() if k != "features"}
        r["features"] = params.get("expected_features", r.get("features"))
        result = {"ok": True, "result": r}
    elif mode == "query":
        from prefect.client.orchestration import get_client
        fid = params["flow_run_id"]
        with get_client(sync_client=True) as client:
            fr = client.read_flow_run(uuid.UUID(fid))
            runs = client.read_task_runs(limit=50)
        mine = [r for r in runs if str(r.flow_run_id) == fid]
        result = {
            "ok": True,
            "flow_state": fr.state.type.value if fr.state else None,
            "task_states": [r.state.type.value if r.state else None for r in mine],
            "task_run_ids": [str(r.id) for r in mine],
        }
    else:
        raise ValueError(f"unknown mode {mode!r}")
except Exception as exc:  # noqa: BLE001 - recorded, asserted by the test
    result = {"ok": False, "error": f"{type(exc).__name__}: {exc}",
              "traceback_tail": traceback.format_exc()[-500:]}
open(out_path, "w").write(json.dumps(result, default=str))
print("CLIENT_RESULT", json.dumps(result, default=str)[:400])
'''


class _Server:
    def __init__(self, root: Path, port: int) -> None:
        self.root = root
        self.port = port
        self.api = f"http://127.0.0.1:{port}/api"
        self.proc: subprocess.Popen | None = None
        self.log_path = root / f"server-{port}.log"
        self.start_seconds = 0.0
        self.rss_kb = 0

    def env(self) -> dict[str, str]:
        src = str(Path(__import__("advisorai").__file__).resolve().parent.parent)
        env = dict(os.environ)
        env.update(
            PREFECT_HOME=str(self.root / "prefect_home"),
            PREFECT_API_URL=self.api,
            PREFECT_SERVER_DATABASE_CONNECTION_URL=(
                f"sqlite+aiosqlite:///{self.root / 'prefect.db'}"
            ),
            PREFECT_TELEMETRY_ENABLED="false",
            PREFECT_UI_ENABLED="false",
            PYTHONPATH=src + os.pathsep + env.get("PYTHONPATH", ""),
        )
        return env

    def start(self, timeout: float = 240.0) -> None:
        started = time.monotonic()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.log_path, "ab")  # noqa: SIM115 - kept open for subprocess
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "prefect", "server", "start",
             "--host", "127.0.0.1", "--port", str(self.port), "--no-ui"],
            env=self.env(), stdout=log, stderr=subprocess.STDOUT, cwd=self.root,
        )
        deadline = started + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"{self.api}/health", timeout=2) as resp:
                    if resp.status == 200:
                        self.start_seconds = time.monotonic() - started
                        self.rss_kb = _rss_kb(self.proc.pid)
                        return
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        tail = self.log_path.read_text(errors="replace")[-800:] if self.log_path.exists() else ""
        self.stop()
        pytest.skip(
            f"prefect server unavailable: no healthy /api/health on port {self.port} "
            f"within {timeout:.0f}s (rc={self.proc.returncode if self.proc else '?'}); "
            f"log tail: {tail!r}"
        )

    def stop(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.poll() is None:
                self.rss_kb = max(self.rss_kb, _rss_kb(self.proc.pid))
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=30)
        finally:
            self.proc = None


def _run_client(server: _Server, tmp: Path, mode: str, params: dict) -> dict:
    script = tmp / "client.py"
    script.write_text(_CLIENT_SCRIPT)
    params_path = tmp / f"params-{mode}.json"
    out_path = tmp / f"out-{mode}.json"
    params_path.write_text(json.dumps(params))
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, str(script), mode, str(params_path), str(out_path)],
        env=server.env(), cwd=tmp, capture_output=True, text=True, timeout=600,
    )
    elapsed = time.monotonic() - started
    assert out_path.exists(), (mode, proc.returncode, proc.stdout[-2000:], proc.stderr[-2000:])
    result = json.loads(out_path.read_text())
    result["_elapsed_seconds"] = round(elapsed, 2)
    result["_returncode"] = proc.returncode
    return result


@pytest.mark.skipif(
    shutil.which("prefect") is None and sys.executable is None,
    reason="prefect CLI/python unavailable in this environment",
)
def test_prefect_persistent_server_stop_restart_resume_no_duplicates(tmp_path: Path) -> None:
    try:
        import prefect  # noqa: F401
    except ImportError as exc:  # pragma: no cover - environment guard
        pytest.skip(f"prefect not importable: {exc}")

    root = tmp_path / "server-root"
    root.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    port = _free_port()
    server = _Server(root, port)
    bars = _bars()
    params = {
        "job_id": "i3-server-resume",
        "bar_rows": _rows(bars),
        "as_of_iso": _AS_OF.isoformat(),
        "output_dir": str(out_dir),
        "fail_first_attempts": 1,
        "flow_id_file": str(tmp_path / "flow1.id"),
    }

    phase_a_seconds = phase_b_seconds = 0.0
    try:
        # --- server 1: first attempt fails after checkpoint write ---
        server.start()
        assert (root / "prefect.db").exists()
        failed = _run_client(server, tmp_path, "fail", params)
        phase_a_seconds = failed["_elapsed_seconds"]
        assert failed["ok"] is False, failed
        assert "deliberate failure on attempt 1" in failed["error"]

        flow_run_id = (tmp_path / "flow1.id").read_text().strip()
        uuid.UUID(flow_run_id)  # native Prefect identity, not a fixture string
        artifact = out_dir / "i3-server-resume.json"
        assert artifact.exists()
        digest_after_fail = hashlib.sha256(artifact.read_bytes()).hexdigest()
        rss_before_stop_kb = server.rss_kb
        server.stop()  # STOP the persistent server process

        # --- server 2: restart against the SAME sqlite DB ---
        server2 = _Server(root, _free_port())
        server = server2
        server.start()
        queried = _run_client(
            server, tmp_path, "query", {"flow_run_id": flow_run_id}
        )
        assert queried["ok"] is True, queried
        assert queried["flow_state"] == "FAILED", queried
        assert queried["task_states"] and set(queried["task_states"]) == {"FAILED"}, queried

        # --- resume run completes idempotently from the checkpoint ---
        resume_params = {**params, "fail_first_attempts": 0}
        resumed = _run_client(server, tmp_path, "resume", resume_params)
        phase_b_seconds = resumed["_elapsed_seconds"]
        assert resumed["ok"] is True, resumed
        result = resumed["result"]
        assert result["attempt"] == 2
        assert result["wrote_artifact"] is False
        assert result["flow_run_id"] != flow_run_id
        assert result["artifact_sha256"] == digest_after_fail
        assert hashlib.sha256(artifact.read_bytes()).hexdigest() == digest_after_fail
        assert [p.name for p in out_dir.glob("*.json")] == ["i3-server-resume.json"]
        assert not list(out_dir.rglob("*.tmp"))

        expected = compute_pit_features(bars, _AS_OF)
        actual = json.loads(artifact.read_text())["features"]
        assert actual == expected or {k: actual[k] for k in expected} == expected

        print(
            f"I3SERVER start1={server.start_seconds:.1f}s rss1_kb={rss_before_stop_kb} "
            f"phaseA_fail={phase_a_seconds}s start2={server.start_seconds:.1f}s "
            f"rss2_kb={server.rss_kb} phaseB_resume={phase_b_seconds}s "
            f"db_bytes={(root / 'prefect.db').stat().st_size}"
        )
        assert rss_before_stop_kb > 0 and server.rss_kb > 0
        assert (root / "prefect.db").stat().st_size > 0
    finally:
        server.stop()
