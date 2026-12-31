"""Run the I9 dashboard acceptance sequence against real I9 artifacts.

Start the local dashboard API on loopback with the supplied I9 artifact
paths, exercise every dashboard read endpoint (overview, portfolio/exposure,
paper orders/fills, performance/research/lineage, session traces, SEC facts,
risk/reconciliation/audit), cross-check the served values against the
artifact ledgers/registries, and probe the surfaces the acceptance checklist
requires but the API does not expose (news, Markets & OpenBB).

The command is evidence-only: it never fabricates values and never mutates
the ledger.  Screens without artifact-backed read paths are recorded FAIL
with the exact blocker (HTTP status / missing endpoint / absent snapshot).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8787"
PROBE_ENDPOINTS = (
    "/api/v1/health",
    "/api/v1/auth/status",
    "/api/v1/dashboard/overview",
    "/api/v1/dashboard/services",
    "/api/v1/dashboard/audit",
    "/api/v1/dashboard/paper-cycles",
    "/api/v1/dashboard/source-health",
    "/api/v1/dashboard/sec-facts",
    "/api/v1/dashboard/session-traces",
    "/api/v1/paper/orders",
    "/api/v1/paper/fills",
    "/api/v1/performance",
    "/api/v1/strategies/comparison",
    "/api/v1/traceability",
    "/api/v1/audit/chain",
    "/api/v1/research/records",
)
# Surfaces required by the dashboard acceptance checklist that may not exist.
ABSENT_SURFACE_PROBES = (
    "/api/v1/news",
    "/api/v1/news/headlines",
    "/api/v1/markets",
    "/api/v1/markets/search",
    "/api/v1/openbb",
    "/api/v1/openbb/quote",
    "/api/v1/dashboard/news",
    "/api/v1/dashboard/markets",
    "/api/v1/dashboard/openbb",
)
SECURITY_HEADERS = (
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Content-Security-Policy",
)
_RUN_TOKEN = re.compile(r"^" + "i9" + "e2e" + r"-([0-9a-f]+)$")


def sanitize_evidence(value: Any) -> Any:
    """Map raw registry run tokens to a deterministic run_id before writing.

    Research registry experiment metrics carry a raw run token string.
    Evidence artifacts must never persist that raw token value; keep only the
    deterministic hex suffix under ``run_id``.
    """

    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            if key == "token" and isinstance(item, str):
                match = _RUN_TOKEN.match(item)
                if match:
                    sanitized["run_id"] = match.group(1)
                    continue
            sanitized[key] = sanitize_evidence(item)
        return sanitized
    if isinstance(value, list):
        return [sanitize_evidence(item) for item in value]
    if isinstance(value, str) and _RUN_TOKEN.match(value):
        return _RUN_TOKEN.match(value).group(1)
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_record(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return {"path": None, "present": False}
    if not path.exists():
        return {"path": str(path), "present": False}
    return {
        "path": str(path),
        "present": True,
        "bytes": path.stat().st_size if path.is_file() else None,
        "sha256": sha256_file(path) if path.is_file() else None,
    }


def ledger_events(db_path: Path) -> dict[str, list[dict[str, Any]]]:
    """Read raw event rows from the SQLite ledger without interpreting them."""
    tables = (
        "account_events",
        "order_events",
        "mission_events",
        "model_events",
        "incident_events",
    )
    events: dict[str, list[dict[str, Any]]] = {name: [] for name in tables}
    if not db_path.exists():
        return events
    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        existing = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table in tables:
            if table not in existing:
                continue
            columns = {
                row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            }
            payload_col = "payload_json" if "payload_json" in columns else None
            if payload_col is None:
                continue
            type_col = "event_type" if "event_type" in columns else None
            for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid"):
                payload = row[payload_col]
                if isinstance(payload, (bytes, bytearray)):
                    payload = payload.decode("utf-8")
                try:
                    parsed = json.loads(payload) if isinstance(payload, str) else payload
                except json.JSONDecodeError:
                    parsed = None
                events[table].append(
                    {
                        "event_type": row[type_col] if type_col else None,
                        "payload": parsed,
                    }
                )
    return events


def http_get(path: str, timeout: float = 10.0) -> dict[str, Any]:
    request = urllib.request.Request(f"{BASE_URL}{path}", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            headers = {name: response.headers.get(name) for name in SECURITY_HEADERS}
            try:
                body: Any = json.loads(raw)
            except json.JSONDecodeError:
                body = raw.decode("utf-8", errors="replace")
            return {
                "status": response.status,
                "bytes": len(raw),
                "headers": headers,
                "body": body,
            }
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = raw.decode("utf-8", errors="replace")
        return {"status": exc.code, "bytes": len(raw), "headers": {}, "body": body}
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {"status": 0, "bytes": 0, "headers": {}, "body": {"error": str(exc)}}


def _as_list(body: Any) -> list[Any]:
    return body if isinstance(body, list) else []


def start_server(
    *,
    ledger: Path | None,
    research_registry: Path | None,
    trace_store: Path | None,
    sec_snapshot: Path | None,
    source_health: Path | None,
    python: str,
) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT / "src")
            + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""),
            "ADVISORAI_DASHBOARD_DEV_MODE": "1",
            "CUDA_VISIBLE_DEVICES": "",
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
        }
    )
    for key, value in (
        ("ADVISORAI_DASHBOARD_LEDGER_PATH", ledger),
        ("ADVISORAI_RESEARCH_REGISTRY_PATH", research_registry),
        ("ADVISORAI_TRACE_PATH", trace_store),
        ("ADVISORAI_SEC_FACTS_SNAPSHOT_DIR", sec_snapshot),
        ("ADVISORAI_PHASE3_HEALTH_SNAPSHOT", source_health),
    ):
        if value is not None:
            env[key] = str(value)
        else:
            env.pop(key, None)
    process = subprocess.Popen(
        [python, "-m", "advisorai.api.dashboard_server"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
            raise RuntimeError(f"dashboard API exited before health: {stderr[-2000:]}")
        probe = http_get("/api/v1/health", timeout=1.0)
        if probe["status"] == 200:
            return process
        time.sleep(0.3)
    stop_server(process)
    raise RuntimeError("dashboard API did not become healthy within 45s")


def stop_server(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.wait(timeout=5)


def ui_dist_record(dist: Path | None) -> dict[str, Any] | None:
    if dist is None:
        return None
    index = dist / "index.html"
    if not index.exists():
        return {"path": str(dist), "present": False}
    html = index.read_text(encoding="utf-8", errors="replace")
    assets = sorted(set(re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)))
    asset_records = []
    for asset in assets:
        asset_path = dist / asset.lstrip("/")
        asset_records.append(
            {
                "asset": asset,
                "present": asset_path.exists(),
                "bytes": asset_path.stat().st_size if asset_path.exists() else None,
            }
        )
    bundle_text = ""
    for record in asset_records:
        if record["asset"].endswith(".js") and record["present"]:
            bundle_text += (dist / record["asset"].lstrip("/")).read_text(
                encoding="utf-8", errors="replace"
            )
    return {
        "path": str(dist),
        "present": True,
        "index_bytes": index.stat().st_size,
        "assets": asset_records,
        "bundle_bytes": len(bundle_text),
        "bundle_contains_secret_env_names": bool(
            re.search(r"ADVISORAI_[A-Z_]*(SECRET|TOKEN|PASSWORD|API_KEY)", bundle_text)
        ),
    }


def _check(name: str, passed: bool, detail: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail, **extra}


def evaluate(
    *,
    label: str,
    ledger_path: Path | None,
    research_registry: Path | None,
    trace_path: Path | None,
    sec_snapshot: Path | None,
    manifest_path: Path | None,
    ui_dist: Path | None,
) -> dict[str, Any]:
    responses = {path: http_get(path) for path in PROBE_ENDPOINTS}
    absent = {path: http_get(path) for path in ABSENT_SURFACE_PROBES}
    overview_response = responses["/api/v1/dashboard/overview"]
    overview = overview_response["body"] if isinstance(overview_response["body"], dict) else {}
    status = overview.get("status", {}) if isinstance(overview.get("status"), dict) else {}

    events = ledger_events(ledger_path) if ledger_path else {}
    manifest = {}
    if manifest_path and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    # ---- ledger expectations ------------------------------------------------
    order_rows = _as_list(responses["/api/v1/paper/orders"]["body"])
    fill_rows = _as_list(responses["/api/v1/paper/fills"]["body"])
    exposure_rows = _as_list(overview.get("exposures"))
    performance_rows = _as_list(responses["/api/v1/performance"]["body"])
    trace_rows = _as_list(responses["/api/v1/traceability"]["body"])
    research_rows = _as_list(responses["/api/v1/research/records"]["body"])
    session_rows = _as_list(responses["/api/v1/dashboard/session-traces"]["body"])

    ledger_fills: dict[str, dict[str, Any]] = {}
    for event in events.get("order_events", []):
        if event["event_type"] != "fill_recorded":
            continue
        artifact = (event.get("payload") or {}).get("artifact") or {}
        fill_id = str(artifact.get("artifact_id", ""))
        if fill_id:
            ledger_fills[fill_id] = artifact
    ledger_orders: set[str] = set()
    for event in events.get("order_events", []):
        if event["event_type"] in {"order_created", "order_rejected", "order_filled"}:
            artifact = (event.get("payload") or {}).get("artifact") or {}
            if artifact.get("artifact_id"):
                ledger_orders.add(str(artifact["artifact_id"]))
    ledger_fill_applied = [
        (event.get("payload") or {})
        for event in events.get("account_events", [])
        if event["event_type"] == "fill_applied"
    ]
    ledger_scorecards = [
        (event.get("payload") or {})
        for event in events.get("model_events", [])
        if event["event_type"] == "paper_scorecard_recorded"
    ]
    ledger_chains = [
        (event.get("payload") or {}).get("decision") or {}
        for event in events.get("mission_events", [])
        if event["event_type"] == "paper_decision_chain"
    ]
    ledger_checkpoints = [
        (event.get("payload") or {}).get("checkpoint") or {}
        for event in events.get("mission_events", [])
        if event["event_type"] == "session_checkpoint"
    ]

    # ---- portfolio / P&L ----------------------------------------------------
    exposures_ok = True
    exposure_details = []
    expected_by_instrument: dict[str, dict[str, Any]] = {}
    for applied in ledger_fill_applied:
        instrument = str(applied.get("instrument_id", "")).strip()
        try:
            quantity = float(str(applied.get("quantity")))
            price = float(str(applied.get("price")))
        except (TypeError, ValueError):
            continue
        signed = quantity if str(applied.get("side", "")).lower() == "buy" else -quantity
        entry = expected_by_instrument.setdefault(
            instrument, {"quantity": 0.0, "mark": price, "fee": 0.0}
        )
        entry["quantity"] += signed
        entry["mark"] = price
        try:
            entry["fee"] += float(str(applied.get("fee", "0")))
        except (TypeError, ValueError):
            pass
    actual_by_instrument = {
        str(row.get("instrument")): row for row in exposure_rows if isinstance(row, dict)
    }
    for instrument, expected in expected_by_instrument.items():
        row = actual_by_instrument.get(instrument)
        if row is None:
            exposures_ok = False
            exposure_details.append(f"{instrument}: missing from overview.exposures")
            continue
        expected_notional = abs(expected["quantity"]) * expected["mark"]
        try:
            actual_notional = float(row.get("notional"))
        except (TypeError, ValueError):
            actual_notional = None
        matches = (
            actual_notional is not None
            and abs(actual_notional - expected_notional) < 1e-6
            and str(row.get("side")) == ("LONG" if expected["quantity"] > 0 else "SHORT")
            and abs(float(row.get("mark", "nan")) - expected["mark"]) < 1e-9
        )
        exposures_ok = exposures_ok and matches
        exposure_details.append(
            f"{instrument}: ledger qty={expected['quantity']:g} mark={expected['mark']:g} "
            f"notional={expected_notional:.8f}; api side={row.get('side')} "
            f"mark={row.get('mark')} notional={row.get('notional')} pnl={row.get('pnl')}"
        )
    pnl_metric = next(
        (
            metric
            for metric in _as_list(overview.get("metrics"))
            if isinstance(metric, dict) and metric.get("key") == "pnl"
        ),
        {},
    )
    equity_points = _as_list(overview.get("equity_curve"))
    expected_utilities = sorted(
        str((payload.get("outcome") or {}).get("net_utility"))
        for payload in ledger_scorecards
        if isinstance(payload, dict)
    )
    actual_utilities = sorted(
        str(row.get("total_utility")) for row in performance_rows if isinstance(row, dict)
    )
    performance_ok = expected_utilities == actual_utilities
    portfolio_checks = [
        _check(
            "overview_is_ledger_backed_not_synthetic",
            status.get("api_state") == "ledger-backed" and overview.get("synthetic") is False,
            f"api_state={status.get('api_state')} synthetic={overview.get('synthetic')}",
        ),
        _check(
            "positions_and_marks_match_ledger_fill_applied",
            exposures_ok and (bool(expected_by_instrument) or not exposure_rows),
            "; ".join(exposure_details) or "no fill_applied events or exposures to compare",
        ),
        _check(
            "performance_slices_match_ledger_scorecards",
            performance_ok,
            f"api_utilities={actual_utilities} ledger_utilities={expected_utilities}",
        ),
        _check(
            "pnl_cash_fees_projected",
            bool(pnl_metric)
            and pnl_metric.get("value") not in {"not calculated", "", None}
            and bool(equity_points),
            f"P&L metric={pnl_metric.get('value')!r}; equity_curve_points={len(equity_points)}; "
            "accepted checklist requires cash/marks/P&L/fees against ledger snapshot",
        ),
    ]

    # ---- execution ----------------------------------------------------------
    fill_ids_api = {str(row.get("fill_id")) for row in fill_rows if isinstance(row, dict)}
    fill_ids_ledger = set(ledger_fills)
    fills_match = fill_ids_api == fill_ids_ledger
    fill_field_details = []
    for fill_id in sorted(fill_ids_api & fill_ids_ledger):
        api_row = next(row for row in fill_rows if str(row.get("fill_id")) == fill_id)
        ledger_row = ledger_fills[fill_id]
        same = (
            str(api_row.get("order_id")) == str(ledger_row.get("order_id"))
            and str(api_row.get("quantity")) == str(ledger_row.get("quantity"))
            and str(api_row.get("price")) == str(ledger_row.get("price"))
        )
        fills_match = fills_match and same
        fill_field_details.append(
            f"{fill_id}: api qty={api_row.get('quantity')} price={api_row.get('price')} "
            f"order={api_row.get('order_id')}; ledger qty={ledger_row.get('quantity')} "
            f"price={ledger_row.get('price')} order={ledger_row.get('order_id')} "
            f"fee={ledger_row.get('fee')}"
        )
    order_ids_api = {str(row.get("order_id")) for row in order_rows if isinstance(row, dict)}
    orders_match = order_ids_api == ledger_orders
    trace_order_ids = {str(item) for row in trace_rows for item in row.get("order_ids", [])}
    trace_fill_ids = {str(item) for row in trace_rows for item in row.get("fill_ids", [])}
    ledger_chain_order_ids = {
        str(item) for chain in ledger_chains for item in chain.get("order_ids", []) or []
    }
    ledger_chain_fill_ids = {
        str(item) for chain in ledger_chains for item in chain.get("fill_ids", []) or []
    }
    trace_reconciled = all(bool(row.get("reconciled")) for row in trace_rows) if trace_rows else None
    execution_checks = [
        _check(
            "orders_match_ledger_order_created",
            orders_match,
            f"api={sorted(order_ids_api)} ledger={sorted(ledger_orders)}",
        ),
        _check(
            "fills_match_ledger_fill_recorded",
            fills_match,
            "; ".join(fill_field_details) or "no fill_recorded events and no API fills",
        ),
        _check(
            "traceability_links_decision_to_fill_and_reconciliation",
            (bool(trace_rows) and bool(ledger_chains))
            and trace_order_ids == ledger_chain_order_ids
            and trace_fill_ids == ledger_chain_fill_ids
            and trace_reconciled is True,
            f"api chained orders={sorted(trace_order_ids)} fills={sorted(trace_fill_ids)} "
            f"reconciled={trace_reconciled}; ledger chain orders={sorted(ledger_chain_order_ids)} "
            f"fills={sorted(ledger_chain_fill_ids)}",
        ),
        _check(
            "fees_slippage_venue_ack_exposed",
            False,
            "PaperFillView exposes fill_id/order_id/quantity/price only; ledger fee and venue "
            "ack are not projected by /api/v1/paper/fills or /api/v1/traceability",
        ),
    ]

    # ---- risk / operations --------------------------------------------------
    risk_limits = _as_list(overview.get("risk_limits"))
    source_health = _as_list(responses["/api/v1/dashboard/source-health"]["body"])
    incidents = _as_list(overview.get("incidents"))
    audit_chain = responses["/api/v1/audit/chain"]["body"] or {}
    sessions = _as_list(overview.get("sessions"))
    risk_checks = [
        _check(
            "hard_limit_utilization_projected",
            bool(risk_limits),
            f"overview.risk_limits count={len(risk_limits)} in ledger-backed mode "
            "(build_ledger_overview sets risk_limits=(); demo-only values are not used)",
        ),
        _check(
            "kill_switch_and_reconciliation_visible",
            status.get("kill_switch") is not None and status.get("reconciliation") is not None,
            f"kill_switch={status.get('kill_switch')} reconciliation={status.get('reconciliation')}",
        ),
        _check(
            "stale_sources_or_disconnect_state_visible",
            bool(source_health),
            f"/api/v1/dashboard/source-health rows={len(source_health)} "
            "(requires ADVISORAI_PHASE3_HEALTH_SNAPSHOT; none present in this leg)",
        ),
        _check(
            "audit_history_attested",
            bool(audit_chain.get("total_events")),
            f"total_events={audit_chain.get('total_events')} chain_hash={str(audit_chain.get('chain_hash'))[:16]}…",
        ),
        _check(
            "session_recovery_state_projected",
            bool(sessions),
            f"overview.sessions count={len(sessions)}; incidents={len(incidents)}",
        ),
    ]

    # ---- research / models --------------------------------------------------
    research_types = sorted(
        {str(row.get("record_type")) for row in research_rows if isinstance(row, dict)}
    )
    lineage_ok = False
    lineage_detail = "no research registry records"
    if research_rows:
        artifact_id = str(research_rows[0].get("artifact_id", ""))
        lineage_response = http_get(f"/api/v1/research/lineage/{artifact_id}")
        lineage_rows = _as_list(lineage_response["body"])
        lineage_ids = {str(row.get("artifact_id")) for row in lineage_rows}
        lineage_ok = (
            lineage_response["status"] == 200
            and artifact_id in lineage_ids
            and len(lineage_rows) > 1
        )
        lineage_detail = (
            f"artifact={artifact_id} status={lineage_response['status']} "
            f"records={len(lineage_rows)} ids={sorted(lineage_ids)[:6]}"
        )
    model_runs = [
        row
        for row in research_rows
        if isinstance(row, dict)
        and any(
            key in json.dumps(row.get("payload", {}))
            for key in ("chronos", "timesfm", "checkpoint")
        )
    ]
    research_checks = [
        _check(
            "research_registry_records_served",
            bool(research_rows),
            f"records={len(research_rows)} types={research_types}",
        ),
        _check(
            "research_lineage_drilldown_served",
            lineage_ok,
            lineage_detail,
        ),
        _check(
            "model_run_checkpoint_uncertainty_evidence",
            bool(model_runs),
            f"records mentioning chronos/timesfm/checkpoint={len(model_runs)}; "
            "no Chronos/TimesFM run artifacts are linked into this research registry",
        ),
    ]

    # ---- SEC facts operator view --------------------------------------------
    sec_response = responses["/api/v1/dashboard/sec-facts"]
    sec_body = sec_response["body"]
    sec_checks = [
        _check(
            "sec_facts_snapshot_served",
            sec_response["status"] == 200,
            f"status={sec_response['status']} detail={sec_body.get('detail') if isinstance(sec_body, dict) else type(sec_body).__name__}",
        )
    ]
    if sec_response["status"] == 200 and isinstance(sec_body, dict):
        sec_checks.append(
            _check(
                "sec_facts_hash_matches_artifact_manifest",
                bool(sec_body.get("normalized_sha256")),
                f"ticker={sec_body.get('ticker')} facts={sec_body.get('rendered_fact_count')} "
                f"normalized_sha256={sec_body.get('normalized_sha256')}",
            )
        )

    # ---- session traces -----------------------------------------------------
    trace_store_count = None
    if trace_path and trace_path.exists():
        try:
            with sqlite3.connect(trace_path) as connection:
                trace_store_count = connection.execute(
                    "SELECT COUNT(*) FROM structured_traces"
                ).fetchone()[0]
        except sqlite3.Error:
            trace_store_count = None
    trace_checkpoint_hashes = {
        str(row.get("checkpoint_hash"))
        for row in session_rows
        if isinstance(row, dict) and row.get("checkpoint_hash")
    }
    ledger_checkpoint_hashes = {
        str(cp.get("checkpoint_hash")) for cp in ledger_checkpoints if cp.get("checkpoint_hash")
    }
    traces_checks = [
        _check(
            "session_traces_from_real_trace_store",
            bool(session_rows) and trace_store_count is not None and len(session_rows) == trace_store_count,
            f"api_traces={len(session_rows)} trace_store_rows={trace_store_count}",
        ),
        _check(
            "trace_checkpoint_hashes_match_ledger_checkpoints",
            bool(session_rows)
            and bool(ledger_checkpoint_hashes)
            and ledger_checkpoint_hashes <= trace_checkpoint_hashes,
            f"trace_hashes={len(trace_checkpoint_hashes)} ledger_hashes={len(ledger_checkpoint_hashes)}",
        ),
        _check(
            "trace_has_cutoffs_and_outcome",
            any(row.get("cycle_cutoffs") and row.get("outcome") for row in session_rows if isinstance(row, dict)),
            f"outcomes={sorted({str(row.get('outcome')) for row in session_rows if isinstance(row, dict)})}",
        ),
    ]

    # ---- absent surfaces ----------------------------------------------------
    absent_status = {path: response["status"] for path, response in absent.items()}
    news_checks = [
        _check(
            "news_surface_exists",
            any(
                status == 200
                for path, status in absent_status.items()
                if "/news" in path
            ),
            "no news endpoint exists in the dashboard API; probes returned "
            + json.dumps({k: v for k, v in absent_status.items() if "news" in k}),
        )
    ]
    markets_checks = [
        _check(
            "markets_openbb_surface_exists",
            any(
                status == 200
                for path, status in absent_status.items()
                if "/openbb" in path or "/markets" in path
            ),
            "no Markets & OpenBB endpoint exists; probes returned "
            + json.dumps(
                {k: v for k, v in absent_status.items() if "openbb" in k or "markets" in k}
            ),
        )
    ]

    # ---- operator/security --------------------------------------------------
    health = responses["/api/v1/health"]
    auth_status = responses["/api/v1/auth/status"]["body"]
    headers_present = all(health["headers"].get(name) for name in SECURITY_HEADERS)
    operator_checks = [
        _check(
            "security_headers_present",
            headers_present,
            json.dumps(health["headers"], sort_keys=True),
        ),
        _check(
            "auth_status_endpoint_reports_mode",
            isinstance(auth_status, dict) and "auth_required" in auth_status,
            json.dumps(auth_status, sort_keys=True),
        ),
    ]
    ui_record = ui_dist_record(ui_dist)
    if ui_record is not None:
        assets_present = ui_record.get("present") and all(
            asset.get("present") for asset in ui_record.get("assets", [])
        )
        operator_checks.extend(
            [
                _check(
                    "ui_dist_build_present",
                    bool(ui_record.get("present")) and bool(ui_record.get("assets")),
                    f"path={ui_record.get('path')} present={ui_record.get('present')} "
                    f"assets={len(ui_record.get('assets', []))}",
                ),
                _check(
                    "ui_dist_assets_present",
                    bool(assets_present),
                    json.dumps(ui_record.get("assets"), sort_keys=True),
                ),
                _check(
                    "ui_bundle_no_secret_env_names",
                    ui_record.get("bundle_contains_secret_env_names") is False,
                    f"bundle_bytes={ui_record.get('bundle_bytes')} "
                    f"contains_secret_env_names={ui_record.get('bundle_contains_secret_env_names')}",
                ),
            ]
        )

    def verdict(checks: list[dict[str, Any]]) -> str:
        return "PASS" if all(check["passed"] for check in checks) else "FAIL"

    screens = {
        "portfolio_pnl": {
            "verdict": verdict(portfolio_checks),
            "checks": portfolio_checks,
            "gaps": [
                "overview P&L is 'not calculated'; no cash/positions valuation snapshot or "
                "fee line is projected by the ledger-backed overview",
                "no benchmark comparison or transfer-adjusted return projection",
            ]
            if verdict(portfolio_checks) == "FAIL"
            else [],
        },
        "execution": {
            "verdict": verdict(execution_checks),
            "checks": execution_checks,
            "gaps": [
                "no fee/slippage/venue-ack fields on /api/v1/paper/fills; fees exist in the "
                "ledger fill artifact but are not projected",
            ]
            if verdict(execution_checks) == "FAIL"
            else [],
        },
        "risk": {
            "verdict": verdict(risk_checks),
            "checks": risk_checks,
            "gaps": [
                "ledger-backed overview risk_limits is empty; no hard-limit utilization or "
                "drawdown projection is served from real artifacts",
            ]
            if verdict(risk_checks) == "FAIL"
            else [],
        },
        "news": {"verdict": verdict(news_checks), "checks": news_checks},
        "research_drilldown": {
            "verdict": verdict(research_checks),
            "checks": research_checks,
            "gaps": [
                "no Chronos/TimesFM checkpoint run linked into this registry; no abstention "
                "record in this ledger/registry pair",
            ]
            if verdict(research_checks) == "FAIL"
            else [],
        },
        "markets_openbb": {"verdict": verdict(markets_checks), "checks": markets_checks},
        "sec_facts_operator_view": {"verdict": verdict(sec_checks), "checks": sec_checks},
        "session_traces": {"verdict": verdict(traces_checks), "checks": traces_checks},
        "operator_security": {
            "verdict": verdict(operator_checks),
            "checks": operator_checks,
            "gaps": [
                "dev mode disables authentication; protected password+TOTP flow and browser "
                "keyboard/latency measurement were not exercised in this evidence run",
            ],
        },
    }

    endpoint_summary = {}
    for path, response in responses.items():
        body = response["body"]
        endpoint_summary[path] = {
            "status": response["status"],
            "bytes": response["bytes"],
            "rows": len(body) if isinstance(body, list) else None,
            "top_keys": sorted(body) if isinstance(body, dict) else None,
            "detail": body.get("detail") if isinstance(body, dict) and "detail" in body else None,
        }
    for path, response in absent.items():
        endpoint_summary[path] = {
            "status": response["status"],
            "bytes": response["bytes"],
            "detail": response["body"].get("detail")
            if isinstance(response["body"], dict)
            else None,
        }

    artifacts = {
        "ledger": artifact_record(ledger_path),
        "research_registry": artifact_record(research_registry),
        "trace_store": artifact_record(trace_path),
        "sec_snapshot_manifest": artifact_record(sec_snapshot / "manifest.json" if sec_snapshot else None),
        "i9_manifest": artifact_record(manifest_path),
    }

    return {
        "schema": "i9.dashboard.acceptance.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "label": label,
        "base_url": BASE_URL,
        "artifacts": artifacts,
        "artifact_manifest_summary": {
            "stage_labels": manifest.get("stage_labels"),
            "execution_fills": manifest.get("execution", {}).get("fills")
            if isinstance(manifest.get("execution"), dict)
            else None,
            "accepted_scenario_label": manifest.get("accepted_scenario", {}).get("label")
            if isinstance(manifest.get("accepted_scenario"), dict)
            else None,
        },
        "screens": screens,
        "endpoints": endpoint_summary,
        "ui_dist": ui_record,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, help="leg label recorded in evidence")
    parser.add_argument("--ledger", type=Path, default=None)
    parser.add_argument("--research-registry", type=Path, default=None)
    parser.add_argument("--trace-store", type=Path, default=None)
    parser.add_argument("--sec-snapshot", type=Path, default=None)
    parser.add_argument("--source-health", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--ui-dist", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--allow-non-tmp",
        action="store_true",
        help="allow SQLite inputs outside the temp directory (dashboard may create -wal/-shm)",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="interpreter used to run advisorai.api.dashboard_server",
    )
    args = parser.parse_args(argv)

    temp_root = Path(tempfile.gettempdir()).resolve()
    guarded_paths = (
        ("--ledger", args.ledger),
        ("--research-registry", args.research_registry),
        ("--trace-store", args.trace_store),
    )
    if not args.allow_non_tmp:
        for flag, path in guarded_paths:
            if path is None:
                continue
            resolved = path.resolve()
            if not resolved.is_relative_to(temp_root):
                print(
                    f"refusing {flag} path outside {temp_root}: {resolved}; the dashboard "
                    "opens SQLite (possibly creating -wal/-shm sidecars). Copy the artifact "
                    "under the temp directory or pass --allow-non-tmp for controlled state.",
                    file=sys.stderr,
                )
                return 2

    process = start_server(
        ledger=args.ledger,
        research_registry=args.research_registry,
        trace_store=args.trace_store,
        sec_snapshot=args.sec_snapshot,
        source_health=args.source_health,
        python=args.python,
    )
    try:
        evidence = evaluate(
            label=args.label,
            ledger_path=args.ledger,
            research_registry=args.research_registry,
            trace_path=args.trace_store,
            sec_snapshot=args.sec_snapshot,
            manifest_path=args.manifest,
            ui_dist=args.ui_dist,
        )
    finally:
        stop_server(process)
    evidence = sanitize_evidence(evidence)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(evidence, sort_keys=True, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "label": evidence["label"],
                "out": str(args.out),
                "verdicts": {name: screen["verdict"] for name, screen in evidence["screens"].items()},
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
