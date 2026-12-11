"""I3 wave-7: native Hamilton graph + Prefect flow over the REAL SEC PIT snapshot.

Input (read-only, offline): the PR #245 SEC company-facts snapshot
(AAPL `us-gaap/Assets`, USD) at
`/tmp/omp-i5b-facts/artifacts/i5_sec_facts_aapl_assets/` (override with
`I3_SEC_SNAPSHOT_DIR`).  Its manifest hashes are verified fail-closed
before any use, against both the manifest and the pinned
`normalized_sha256` below (the producer's canonical-JSON definition).

Fixture-vs-real: the snapshot is real SEC EDGAR data captured by PR #245;
the engines are the installed Prefect 3.8.1 / Hamilton 1.90.  No network.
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
from datetime import datetime
from pathlib import Path

import pytest

from advisorai.features.sec_pit import (
    SnapshotIntegrityError,
    asof_frozen_bars,
    parse_facts,
    resolve_asof_facts,
    verify_snapshot,
)
from advisorai.orchestration.native import compute_pit_features, research_flow

SNAPSHOT_DIR = Path(
    os.environ.get(
        "I3_SEC_SNAPSHOT_DIR",
        "/tmp/omp-i5b-facts/artifacts/i5_sec_facts_aapl_assets",
    )
)
# Offline pin: manifest normalized_sha256 at capture time (canonical JSON).
PINNED_NORMALIZED_SHA256 = (
    "f54d21861643814b9db52c571f64b3d2bbcab710e533162181189eed50b82b46"
)
EXPECTED_RAW_SHA256 = "72602d245bc4962e457a31e1f739aaefe19839dc51883700d9940595e4a39957"

_T_EARLY = datetime.fromisoformat("2025-09-01T00:00:00+00:00")
_T_MID = datetime.fromisoformat("2025-06-01T00:00:00+00:00")
_T_LATE = datetime.fromisoformat("2026-12-01T00:00:00+00:00")


@pytest.fixture(scope="module")
def sec_facts():
    required = [
        SNAPSHOT_DIR / "normalized_facts.json",
        SNAPSHOT_DIR / "manifest.json",
        SNAPSHOT_DIR / "raw_companyconcept.json",
        SNAPSHOT_DIR / "raw_submissions.json",
    ]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        pytest.skip(
            f"SEC snapshot artifacts absent (missing: {missing}); set "
            f"I3_SEC_SNAPSHOT_DIR to the PR #245 artifacts dir to run offline"
        )
    payload, manifest = verify_snapshot(
        SNAPSHOT_DIR, expected_normalized_sha256=PINNED_NORMALIZED_SHA256
    )
    return parse_facts(payload), manifest


def test_snapshot_manifest_hashes_verified_and_fail_closed(
    sec_facts, tmp_path: Path
) -> None:
    facts, manifest = sec_facts
    assert manifest["ticker"] == "AAPL"
    assert manifest["concept"] == "Assets"
    assert manifest["normalized_sha256"] == PINNED_NORMALIZED_SHA256
    assert manifest["raw_sha256"] == EXPECTED_RAW_SHA256
    assert len(facts) == manifest["fact_count"] == 16
    raw = SNAPSHOT_DIR / "raw_companyconcept.json"
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == EXPECTED_RAW_SHA256

    # Tampered normalized payload -> fail closed.
    tampered = tmp_path / "tampered"
    shutil.copytree(SNAPSHOT_DIR, tampered)
    payload = json.loads((tampered / "normalized_facts.json").read_text())
    payload["facts"][0]["val"] += 1
    (tampered / "normalized_facts.json").write_text(json.dumps(payload))
    with pytest.raises(SnapshotIntegrityError, match="normalized_sha256 mismatch"):
        verify_snapshot(tampered, expected_normalized_sha256=PINNED_NORMALIZED_SHA256)

    # Wrong caller pin -> fail closed even on the genuine snapshot.
    with pytest.raises(SnapshotIntegrityError, match="caller pin"):
        verify_snapshot(SNAPSHOT_DIR, expected_normalized_sha256="0" * 64)

    # Missing raw file -> fail closed.
    incomplete = tmp_path / "incomplete"
    shutil.copytree(SNAPSHOT_DIR, incomplete)
    (incomplete / "raw_companyconcept.json").unlink()
    with pytest.raises(SnapshotIntegrityError, match="raw snapshot file missing"):
        verify_snapshot(incomplete, expected_normalized_sha256=PINNED_NORMALIZED_SHA256)


def test_asof_vintage_resolution_and_leakage(sec_facts) -> None:
    facts, _manifest = sec_facts

    # At the mid cutoff the 2024-09-28 period resolves to the vintage
    # accepted 2025-05-02 (…000057); the later re-filings (2025-08-01,
    # 2025-10-31) are invisible then.
    mid = {f.period_end: f for f in resolve_asof_facts(facts, _T_MID)}
    assert mid["2024-09-28"].accession_number.endswith("000057")
    assert mid["2024-09-28"].first_available_at.isoformat().startswith("2025-05-02")
    assert "2025-09-27" not in mid  # first accepted 2025-10-31: absent at _T_MID

    # Hamilton features at the early cutoff use only facts available then.
    early_bars = asof_frozen_bars(facts, _T_EARLY)
    early = compute_pit_features(early_bars, _T_EARLY)
    assert early["bar_count"] == 4
    assert early["last_close"] == 331_495_000_000.0  # 2025-06-28 period
    assert early["lagged_close"] == 331_233_000_000.0  # 2025-03-29 period
    assert early["return_1"] == pytest.approx(331495000000 / 331233000000 - 1.0)
    assert early["momentum_3"] == pytest.approx(331495000000 / 364980000000 - 1.0)

    # Leakage invariance, non-tautologically: tamper with the raw snapshot
    # payload UPSTREAM of the loader -- absurd values for every fact
    # accepted after _T_EARLY (later restatements included) and two such
    # rows deleted outright -- then feed the mutated payload through
    # parse_facts + the as-of resolver.  Features at _T_EARLY must be
    # unchanged, while features at _T_LATE must change (proving the
    # mutations really reach the resolver when they become visible).
    raw_payload = json.loads((SNAPSHOT_DIR / "normalized_facts.json").read_text())
    mutated_rows = []
    for row in raw_payload["facts"]:
        row = dict(row)
        if datetime.fromisoformat(row["first_available_at"]) > _T_EARLY:
            row["val"] = 999_999_999_999_999  # absurd future/restated value
        mutated_rows.append(row)
    mutated_rows = [
        r
        for i, r in enumerate(mutated_rows)
        if not (
            datetime.fromisoformat(r["first_available_at"]) > _T_EARLY and i % 5 == 0
        )
    ]
    mutated_facts = parse_facts({"facts": mutated_rows})
    assert compute_pit_features(
        asof_frozen_bars(mutated_facts, _T_EARLY), _T_EARLY
    ) == early
    assert compute_pit_features(
        asof_frozen_bars(mutated_facts, _T_LATE), _T_LATE
    ) != compute_pit_features(asof_frozen_bars(facts, _T_LATE), _T_LATE)

    # At the late cutoff all 9 periods resolve to their latest vintages.
    late = compute_pit_features(asof_frozen_bars(facts, _T_LATE), _T_LATE)
    assert late["bar_count"] == 9
    assert late["last_close"] == 404_548_000_000.0  # 2026-09-26 period
    assert late != early


@pytest.fixture(scope="module")
def prefect_harness():
    os.environ.setdefault("PREFECT_TELEMETRY_ENABLED", "false")
    from prefect.testing.utilities import prefect_test_harness

    with prefect_test_harness(server_startup_timeout=180):
        yield


def test_prefect_flow_consumes_sec_pit_features(
    sec_facts, tmp_path: Path, prefect_harness
) -> None:
    facts, _manifest = sec_facts
    bars = asof_frozen_bars(facts, _T_EARLY)
    expected = compute_pit_features(bars, _T_EARLY)
    rows = tuple(
        (b.close_time.isoformat(), b.close, b.available_at.isoformat()) for b in bars
    )

    result = research_flow(
        job_id="i3-sec-assets",
        bar_rows=rows,
        as_of_iso=_T_EARLY.isoformat(),
        output_dir=str(tmp_path),
        fail_first_attempts=1,
    )

    # Existing bounded-retry pattern: failed once, recovered on retry.
    assert result["attempt"] == 2
    assert result["prefect_run_count"] == 2
    assert result["flow_run_id"] and result["task_run_id"]
    assert str(result["prefect_version"]).startswith("3.")
    assert str(result["hamilton_version"]).startswith("1.")

    # The flow's Hamilton features are exactly the direct graph's features
    # over the vintage-resolved SEC series at the cutoff.
    assert result["features"] == expected
    artifact = tmp_path / "i3-sec-assets.json"
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == result["artifact_sha256"]
    assert json.loads(artifact.read_text())["features"] == expected
    assert [p.name for p in tmp_path.glob("*.json")] == ["i3-sec-assets.json"]


# ------------------------------------------------- combined persistent proof
# Persistent-server stop/restart (proven synthetically in #248) COMBINED with
# the real SEC snapshot flow: server subprocess on an on-disk sqlite DB,
# client subprocesses hash-verify the snapshot fail-closed, attempt 1 fails
# after the checkpoint, server STOPPED + restarted on the same DB, failed
# history still FAILED, resume completes with exactly one artifact whose
# features equal the direct Hamilton graph over the vintage-resolved series.

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _rss_kb(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise AssertionError(f"VmRSS not found for pid {pid}")


_SEC_CLIENT_SCRIPT = '''
import json, sys, traceback, uuid
mode, params_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
params = json.loads(open(params_path).read())
result = {"ok": False}
try:
    if mode in ("sec_fail", "sec_resume"):
        from datetime import datetime
        from pathlib import Path as P
        from advisorai.features.sec_pit import (
            asof_frozen_bars, parse_facts, verify_snapshot,
        )
        from advisorai.orchestration.native import research_flow_once
        payload, _man = verify_snapshot(
            P(params["snapshot_dir"]),
            expected_normalized_sha256=params["pin"],
        )
        facts = parse_facts(payload)
        as_of = datetime.fromisoformat(params["as_of_iso"])
        bars = asof_frozen_bars(facts, as_of)
        rows = tuple(
            (b.close_time.isoformat(), b.close, b.available_at.isoformat())
            for b in bars
        )
        r = research_flow_once(
            job_id=params["job_id"], bar_rows=rows,
            as_of_iso=params["as_of_iso"], output_dir=params["output_dir"],
            fail_first_attempts=params["fail_first_attempts"],
            flow_id_file=params.get("flow_id_file", ""),
        )
        r = {k: v for k, v in r.items() if k != "features"}
        result = {"ok": True, "result": r, "bar_count": len(bars)}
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
        import advisorai

        src = str(Path(advisorai.__file__).resolve().parent.parent)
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
        log = open(self.log_path, "ab")  # noqa: SIM115 - held for subprocess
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
        tail = (
            self.log_path.read_text(errors="replace")[-800:]
            if self.log_path.exists()
            else ""
        )
        self.stop()
        pytest.skip(
            f"prefect server unavailable: no healthy /api/health on port "
            f"{self.port} within {timeout:.0f}s; log tail: {tail!r}"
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
    script = tmp / "sec_client.py"
    script.write_text(_SEC_CLIENT_SCRIPT)
    params_path = tmp / f"sec-params-{mode}.json"
    out_path = tmp / f"sec-out-{mode}.json"
    params_path.write_text(json.dumps(params))
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, str(script), mode, str(params_path), str(out_path)],
        env=server.env(), cwd=tmp, capture_output=True, text=True, timeout=600,
    )
    result = json.loads(out_path.read_text()) if out_path.exists() else {
        "ok": False,
        "error": f"client produced no result (rc={proc.returncode})",
        "stdout_tail": proc.stdout[-1000:],
        "stderr_tail": proc.stderr[-1000:],
    }
    result["_elapsed_seconds"] = round(time.monotonic() - started, 2)
    return result


def test_prefect_persistent_server_combined_with_real_sec_snapshot(
    sec_facts, tmp_path: Path
) -> None:
    facts, _manifest = sec_facts
    expected = compute_pit_features(asof_frozen_bars(facts, _T_EARLY), _T_EARLY)

    root = tmp_path / "server-root"
    root.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    server = _Server(root, _free_port())
    params = {
        "job_id": "i3-sec-persistent",
        "snapshot_dir": str(SNAPSHOT_DIR),
        "pin": PINNED_NORMALIZED_SHA256,
        "as_of_iso": _T_EARLY.isoformat(),
        "output_dir": str(out_dir),
        "fail_first_attempts": 1,
        "flow_id_file": str(tmp_path / "flow1.id"),
    }
    try:
        server.start()
        assert (root / "prefect.db").exists()
        failed = _run_client(server, tmp_path, "sec_fail", params)
        assert failed["ok"] is False, failed
        assert "deliberate failure on attempt 1" in failed["error"]

        flow_run_id = (tmp_path / "flow1.id").read_text().strip()
        uuid.UUID(flow_run_id)
        artifact = out_dir / "i3-sec-persistent.json"
        assert artifact.exists()
        digest_after_fail = hashlib.sha256(artifact.read_bytes()).hexdigest()
        rss1_kb = server.rss_kb
        server.stop()

        server = _Server(root, _free_port())
        server.start()
        queried = _run_client(server, tmp_path, "query", {"flow_run_id": flow_run_id})
        assert queried["ok"] is True, queried
        assert queried["flow_state"] == "FAILED", queried
        assert queried["task_states"] and set(queried["task_states"]) == {"FAILED"}, queried

        resumed = _run_client(
            server, tmp_path, "sec_resume", {**params, "fail_first_attempts": 0}
        )
        assert resumed["ok"] is True, resumed
        result = resumed["result"]
        assert resumed["bar_count"] == 4
        assert result["attempt"] == 2
        assert result["wrote_artifact"] is False
        assert result["flow_run_id"] != flow_run_id
        assert result["artifact_sha256"] == digest_after_fail
        assert hashlib.sha256(artifact.read_bytes()).hexdigest() == digest_after_fail
        assert json.loads(artifact.read_text())["features"] == expected
        assert [p.name for p in out_dir.glob("*.json")] == ["i3-sec-persistent.json"]
        assert not list(out_dir.rglob("*.tmp"))
        print(
            f"I3SECSERVER rss1_kb={rss1_kb} rss2_kb={server.rss_kb} "
            f"db_bytes={(root / 'prefect.db').stat().st_size}"
        )
        assert rss1_kb > 0 and server.rss_kb > 0
    finally:
        server.stop()
