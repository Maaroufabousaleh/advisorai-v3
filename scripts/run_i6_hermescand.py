#!/usr/bin/env python3
"""I6-HERMESCAND: upstream-Hermes candidate on the qualified SPY/TLT panel.

Preregistered in ``docs/evidence/i6-hermescand-prereg-2026-12-31.md``
(committed before any dispatch): one bounded Hermes task through the
canonical local endpoint (127.0.0.1:4000/v1, free-first chain, direct
streaming, <=6 dispatches counted at dispatch, >=20 s spacing, retries 0,
supports ``score(series, calendar, idx)`` from the demonstrator spec) writes
a candidate; the candidate is AST-validated host-side and executed ONLY in
a no-network bwrap sandbox on a PIT-sliced copy of the hash-pinned sealed
SPY/TLT snapshot (I5-BARS #425, bars <= 2022-12-31); scoring rule and gate
are verbatim from ``scripts/run_i6_qualreplay.py``. Outcome (accept or
reject, including failure) is persisted to the existing ResearchRegistry
and retrieved by a fresh process. Offline until dispatch; $0 free route,
stop on quota; CPU-only serial env required.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SCHEMA = "advisorai.i6-hermescand/v1"
EXPECTED_BARS_SHA256 = "86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3"
EXPECTED_SEALED_SHA256 = "61d9d7e80d4486cb0d86128284a41f7bd798840f01db295fc0ced3a5f1520539"
SEAL_END = "2022-12-31"
SYMBOLS = ("SPY", "TLT")
NS = "i6-hermescand-v1"
EXPECTED_BASELINE = {"SPY": "0.4917", "TLT": "0.5093"}  # #447 momentum DSL
MOMENTUM_DSL = (
    '{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}'
)
MAX_DISPATCHES = 6
MAX_LEGS = 2
HERMES_WALL_SECONDS = 240
MIN_LEG2_DISPATCH_HEADROOM = 3
SPACING_SECONDS = 20.0
PRIMARY_MODEL = "nvidia/nemotron-3.5-super-vl:free"
FALLBACK_CHAIN = (PRIMARY_MODEL, "liquid/lfm-3-1.7b:free")
ALIAS = "advisor-fast"
MAX_OUTPUT_TOKENS = 8192
EVAL_WALL_SECONDS = 300
PREREG_DOC = "docs/evidence/i6-hermescand-prereg-2026-12-31.md"

_SANDBOX_EVAL_PIT = """
import json, math, sys
sys.path.insert(0, "/sandbox")
from candidate import score
from datetime import datetime, timezone
t0 = datetime.now(timezone.utc).isoformat()
data = json.loads(open("/sandbox/input.json", encoding="utf-8").read())
calendar = data["calendar"]
out = {}
failures = 0
for sym, closes in data["closes"].items():
    row = {}
    for idx, sig in enumerate(calendar):
        cal = calendar[: idx + 1]
        ser = {d: closes[d] for d in cal if d in closes}
        try:
            v = score(ser, cal, len(cal) - 1)
        except Exception:
            failures += 1
            continue
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            failures += 1
            continue
        fv = float(v)
        if math.isfinite(fv):
            row[sig] = fv
        else:
            failures += 1
    out[sym] = row
json.dump({"scores": out, "failures": failures, "started_at": t0},
          open("/sandbox/scores.json", "w", encoding="utf-8"))
print("ok")
"""


def _uid(kind: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"{NS}:{kind}")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _streaming_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"module_load_failed:{path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def port_open(port: int = 4000) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(2.0)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def candidate_spec(pcd) -> str:
    return pcd.CANDIDATE_SPEC


def build_packet_for(pcd, full_sha: str, sealed_sha: str) -> dict:
    return {
        "panel": {
            "name": "etf-daily-2015-2025-v1-sealed-2022-12-31",
            "symbols": list(SYMBOLS),
            "bars_sha256": full_sha,
            "sealed_snapshot_sha256": sealed_sha,
            "seal_end": SEAL_END,
            "rows_per_symbol": 2014,
            "close_field": "adj_close mapped to close",
            "gaps": [
                "G1 AAPL bars absent (leg omitted, not fabricated)",
                "G2-G7 inherited from I5-BARS #425",
            ],
        },
        "source_context_citation_only": {
            "paper": (
                "Moskowitz, Ouellette & Pedersen (2012), Time series momentum, "
                "Journal of Financial Economics, DOI 10.1016/j.jfineco.2011.11.003"
            ),
            "use": "citation_only; no full text fetched or reproduced",
        },
        "specification": pcd.CANDIDATE_SPEC,
    }


def _hit_rate_dsl(source: str, series: dict) -> tuple[str, int, int]:
    """Verbatim I6-QUALREPLAY #447 rule: sign vs next-bar (close - open)."""
    from advisorai.research import factors as dsl

    values = dsl.evaluate(dsl.parse(source), series).values
    correct = total = 0
    for i in range(len(values) - 1):
        nxt = series["close"][i + 1] - series["open"][i + 1]
        if values[i] == 0 or nxt == 0:
            continue
        total += 1
        correct += int((values[i] > 0) == (nxt > 0))
    return (f"{correct / total:.4f}" if total else "0.0000"), correct, total


def _hit_rate_candidate(
    scores_row: dict, series: dict, calendar: list[str]
) -> tuple[str, int, int]:
    """Same rule applied to Hermes candidate scores (None = no prediction)."""
    values = [scores_row.get(d) for d in calendar]
    correct = total = 0
    for i in range(len(values) - 1):
        v = values[i]
        if v is None or v == 0:
            continue
        nxt = series["close"][i + 1] - series["open"][i + 1]
        if nxt == 0:
            continue
        total += 1
        correct += int((v > 0) == (nxt > 0))
    return (f"{correct / total:.4f}" if total else "0.0000"), correct, total


def run_sandbox_evaluation(
    *,
    candidate_source: str,
    calendar: list[str],
    closes: dict,
    hermes_venv: Path,
    hermes_clone: Path,
    work: Path,
    pcd,
) -> dict:
    """Candidate executes ONLY here: bwrap, no network, timeout-bounded."""
    sandbox_dir = work / "eval-sandbox"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    (sandbox_dir / "candidate.py").write_text(candidate_source)
    (sandbox_dir / "eval_runner.py").write_text(_SANDBOX_EVAL_PIT)
    (sandbox_dir / "input.json").write_text(
        json.dumps({"calendar": calendar, "closes": closes})
    )
    child_env = {
        "HOME": "/sandbox",
        "TMPDIR": "/sandbox",
        "PATH": f"{hermes_venv}/bin:/usr/bin:/bin",
        "PYTHONUNBUFFERED": "1",
    }
    cmd = pcd.build_bwrap_command(
        hermes_venv=hermes_venv,
        hermes_clone=hermes_clone,
        sandbox_dir=sandbox_dir,
        child_env=child_env,
        inner_argv=[str(hermes_venv / "bin" / "python"), "/sandbox/eval_runner.py"],
        share_net=False,
    )
    record: dict[str, object] = {
        "share_net": "--share-net" in cmd,
        "unshare_flags": [a for a in cmd if a.startswith("--unshare")],
        "cap_drop_all": "--cap-drop" in cmd,
        "clearenv": "--clearenv" in cmd,
        "pit_sliced": "calendar[: idx + 1] and closes restricted to <= decision date",
    }
    try:
        done = subprocess.run(
            cmd, capture_output=True, text=True, timeout=EVAL_WALL_SECONDS
        )
        record["exit_code"] = done.returncode
        record["stdout_tail"] = (done.stdout or "")[-400:]
        record["stderr_tail"] = (done.stderr or "")[-800:]
        scores_path = sandbox_dir / "scores.json"
        if done.returncode != 0 or not scores_path.is_file():
            raise RuntimeError(
                f"sandbox_eval_failed:exit={done.returncode}"
                f" stderr_tail={(done.stderr or '')[-300:]!r}"
                f" stdout_tail={(done.stdout or '')[-200:]!r}"
            )
        data = json.loads(scores_path.read_text(encoding="utf-8"))
        record["status"] = "completed"
        record["sandbox_failures"] = data.get("failures")
        record["scores"] = data.get("scores", {})
    except subprocess.TimeoutExpired:
        record["status"] = "failed"
        record["failure"] = "sandbox_eval_timeout"
    except Exception as exc:
        record["status"] = "failed"
        record["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    return record


def run_hermes_leg_once(
    *,
    e2e,
    smoke,
    hermes_token: str,
    hermes_venv: Path,
    hermes_clone: Path,
    work: Path,
    prompt: str,
    wall_seconds: int = HERMES_WALL_SECONDS,
) -> dict:
    """One Hermes leg via canonical endpoint, direct streaming, isolated netns."""
    result: dict[str, object] = {"status": "not_run"}
    sandbox_dir = work / "sandbox"
    (sandbox_dir / "hermes-home").mkdir(parents=True, exist_ok=True)
    (sandbox_dir / "tmp").mkdir(parents=True, exist_ok=True)
    relay_proc = None
    uds_path: Path | None = None
    try:
        result["streaming"] = {
            "mode": "direct_endpoint_streaming",
            "shim_used": False,
            "relay_target": f"{e2e.ENDPOINT_HOST}:{e2e.ENDPOINT_PORT}",
            "hermes_wall_seconds_cap": wall_seconds,
        }
        inner_port = e2e._free_port()
        inner_base = f"http://127.0.0.1:{inner_port}/v1"
        (sandbox_dir / "hermes-home" / "config.yaml").write_text(
            e2e.hermes_config(inner_base), encoding="utf-8"
        )
        relay_src = ROOT / "src" / "advisorai" / "capabilities" / "loopback_relay.py"
        (sandbox_dir / "loopback_relay.py").write_text(
            relay_src.read_text(encoding="utf-8"), encoding="utf-8"
        )
        relay_core = smoke._relay_core()
        uds_path = relay_core.make_short_uds_path()
        relay_log_path = work / "relay.log"
        with relay_log_path.open("w", encoding="utf-8") as log_fh:
            relay_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-u",
                    str(ROOT / "scripts" / "loopback_relay.py"),
                    "--uds",
                    str(uds_path),
                    "--tcp-host",
                    e2e.ENDPOINT_HOST,
                    "--tcp-port",
                    str(e2e.ENDPOINT_PORT),
                ],
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
                env=relay_core.build_relay_child_env(),
            )
        deadline = time.monotonic() + 15
        relay_ready = False
        while time.monotonic() < deadline:
            if relay_proc.poll() is not None:
                break
            if relay_core.probe_uds_connectable(str(uds_path)):
                relay_ready = True
                break
            time.sleep(0.1)
        if not relay_ready:
            _tail = (
                relay_log_path.read_text(encoding="utf-8", errors="ignore")[-300:]
                if relay_log_path.is_file()
                else ""
            )
            raise RuntimeError(
                f"endpoint_relay_not_ready:exit={relay_proc.poll()}:"
                f"log_tail={' '.join(_tail.split())[-300:]}"
            )

        child_env = smoke.build_child_env(
            synthetic_key=hermes_token, proxy_base_url=inner_base
        )
        bwrap_kwargs = {
            "network_mode": "isolated",
            "proxy_uds_path": uds_path,
            "proxy_tcp_port": inner_port,
        }

        def bwrap_probe(code: str, extra_env: dict[str, str] | None = None):
            env = dict(child_env)
            if extra_env:
                env.update(extra_env)
            cmd = smoke.build_bwrap_command(
                hermes_venv=hermes_venv,
                hermes_clone=hermes_clone,
                sandbox_dir=sandbox_dir,
                child_env=env,
                inner_argv=[str(hermes_venv / "bin" / "python"), "-c", code],
                **bwrap_kwargs,
            )
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                raise RuntimeError(
                    f"probe_failed:exit={proc.returncode}:{proc.stderr[-300:]}"
                )
            return json.loads(proc.stdout.strip().splitlines()[-1])

        env_report = bwrap_probe(smoke._ENV_PROBE_CODE)
        result["child_env_names"] = sorted(env_report["env"])
        result["isolation_probe"] = bwrap_probe(
            e2e._ISOLATION_PROBE_CODE, {"E2E_INNER_PORT": str(inner_port)}
        )

        result["prompt_sha256"] = _sha256_text(prompt)
        result["hermes_config_model"] = e2e.ALIAS
        hermes_argv = [
            str(hermes_venv / "bin" / "hermes"),
            "-z",
            prompt,
            "--provider",
            "custom",
            "-m",
            e2e.ALIAS,
            "-t",
            "file",
            "--usage-file",
            "/sandbox/usage.json",
        ]
        hermes_env = dict(child_env)
        hermes_env.update(
            {
                "HERMES_API_TIMEOUT": "900",
                "HERMES_STREAM_READ_TIMEOUT": "900",
                "HERMES_STREAM_STALE_TIMEOUT": "900",
            }
        )
        cmd = smoke.build_bwrap_command(
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            sandbox_dir=sandbox_dir,
            child_env=hermes_env,
            inner_argv=hermes_argv,
            **bwrap_kwargs,
        )
        result["bwrap_net_unshared"] = "--share-net" not in cmd
        started = time.monotonic()
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=wall_seconds)
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        result["exit_code"] = completed.returncode
        result["stdout_tail"] = (completed.stdout or "")[-300:]
        result["stderr_tail"] = (completed.stderr or "")[-800:]
        usage_path = sandbox_dir / "usage.json"
        usage = (
            json.loads(usage_path.read_text(encoding="utf-8"))
            if usage_path.is_file()
            else {}
        )
        result["usage"] = {
            k: usage.get(k)
            for k in (
                "api_calls",
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "estimated_cost_usd",
                "cost_status",
                "model",
                "completed",
                "failed",
            )
        }
        artifact = sandbox_dir / "candidate.py"
        if artifact.is_file():
            raw = artifact.read_text(encoding="utf-8")
            result["artifact_sha256"] = _sha256_text(raw)
            result["candidate_source"] = raw
            result["validator"] = "passed_pending_ast"
        else:
            result["validator"] = "failed:hermes_artifact_missing"
        result["status"] = (
            "completed" if result.get("validator") == "passed_pending_ast" else "failed"
        )
    except Exception as exc:
        result["status"] = "failed"
        result["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if relay_proc is not None and relay_proc.poll() is None:
            relay_proc.terminate()
            try:
                relay_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                relay_proc.kill()
                relay_proc.wait(timeout=10)
        if uds_path is not None:
            shutil.rmtree(uds_path.parent, ignore_errors=True)
    return result


def _build_delegate(*, e2e, smoke, api_key: str, work: Path, pacing, log: list):
    """Same canonical free-first chain as run_local_endpoint_e2e, retries 0."""
    from advisorai.gateway.core import GatewayRecorder
    from advisorai.gateway.free_route import FreeFirstGatewayAdapter
    from advisorai.gateway.prompt_cache import ExactResponseCache
    from advisorai.integrations.http import HttpClientConfig, SafeHttpClient
    from advisorai.integrations.llm import OpenAICompatibleGatewayAdapter
    from advisorai.ports import GatewayRoute

    work.mkdir(parents=True, exist_ok=True)
    route = GatewayRoute(
        provider="openrouter",
        model=e2e.MUSE,
        gateway="openrouter",
        endpoint_variant="openrouter-direct",
        retention_policy="provider-terms",
        training_policy="public-only-contract",
        terms_verified=True,
        terms_reference="contract:public-v1",
    )
    client = SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=("openrouter.ai",),
            user_agent="advisorai-v3/i6-hermescand",
        ),
        base_url="https://openrouter.ai/api/v1",
        secret_values={"OPENROUTER_API_KEY": api_key},
    )
    template = OpenAICompatibleGatewayAdapter(route, client, api_key=api_key)
    recorder = GatewayRecorder()
    free = FreeFirstGatewayAdapter(
        route=route,
        adapter_factory=template.for_route,
        catalogue=template.get_models_catalogue,
        candidate_models=FALLBACK_CHAIN,
        pinned_model=PRIMARY_MODEL,
        daily_budget_path=work / "free-daily-budget.json",
        catalogue_file_cache_path=work / "catalogue-cache.json",
        max_retries=0,
        requests_per_minute=6.0,
        recorder=recorder,
    )
    cache = ExactResponseCache(work / "exact-cache.jsonl", ttl_seconds=3600.0)
    return e2e.LoggingCacheDelegate(
        free, cache=cache, recorder=recorder, pacing=pacing, log=log
    )


def run_endpoint_leg(
    *,
    e2e,
    smoke,
    plaintexts: dict[str, str],
    real_key: str,
    hermes_venv: Path,
    hermes_clone: Path,
    work: Path,
    pacing,
    delegate_log: list,
    leg_label: str,
    prompt: str,
) -> dict:
    """Start endpoint, auth probes (no upstream), one Hermes leg, stop endpoint."""
    from advisorai.api.local_endpoint import create_local_endpoint_app, load_agent_tokens
    from advisorai.gateway.core import GatewayRecorder
    from advisorai.ports import GenerationBudget

    tokens_path = ROOT / ".advisorai-coord" / "local-endpoint-e2e.tokens.json"
    tokens = load_agent_tokens(tokens_path)
    budget = GenerationBudget(
        max_output_tokens=MAX_OUTPUT_TOKENS,
        max_expected_cost_usd=0.01,
        max_billed_cost_usd=0.01,
        timeout_seconds=120,
        maximum_attempts=1,
    )
    delegate = _build_delegate(
        e2e=e2e,
        smoke=smoke,
        api_key=real_key,
        work=work / "delegate",
        pacing=pacing,
        log=delegate_log,
    )
    app = create_local_endpoint_app(
        tokens=tokens,
        gateway=delegate,
        recorder=GatewayRecorder(),
        budget_approved=False,
        host=e2e.ENDPOINT_HOST,
        port=e2e.ENDPOINT_PORT,
        generation_budget=budget,
    )
    server, thread = e2e.start_endpoint(app)
    record: dict[str, object] = {"leg": leg_label, "endpoint_stopped": False}
    try:
        if not e2e.wait_ready(plaintexts["e2e-curl"]):
            raise RuntimeError("endpoint_not_ready")
        record["endpoint_started"] = True
        s401, b401 = e2e.http_json(
            "GET", "/v1/models", token="adv_local_wrong-token-e2e"
        )
        s200, b200 = e2e.http_json("GET", "/v1/models", token=plaintexts["e2e-curl"])
        models = b200.get("data", []) if isinstance(b200, dict) else []
        paid_status, paid_body = e2e.http_json(
            "POST",
            "/v1/chat/completions",
            token=plaintexts["e2e-curl"],
            body={
                "model": "advisor-paid",
                "messages": [{"role": "user", "content": "paid probe"}],
            },
        )
        record["auth"] = {
            "wrong_token_status": s401,
            "wrong_token_code": (b401.get("error") or {}).get("code")
            if isinstance(b401, dict)
            else None,
            "correct_token_status": s200,
            "visible_aliases": [m.get("id") for m in models if isinstance(m, dict)],
            "all_paid_false": all(
                m.get("paid") is False for m in models if isinstance(m, dict)
            ),
            "budget_approved": False,
            "paid_probe_status": paid_status,
            "paid_probe_code": (paid_body.get("error") or {}).get("code")
            if isinstance(paid_body, dict)
            else None,
        }
        pacing.label = leg_label
        record["hermes"] = run_hermes_leg_once(
            e2e=e2e,
            smoke=smoke,
            hermes_token=plaintexts["e2e-hermes"],
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            work=work,
            prompt=prompt,
        )
    except Exception as exc:
        record["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        e2e.stop_endpoint(server, thread)
        record["endpoint_stopped"] = True
        record["port_4000_free_after_stop"] = not port_open(e2e.ENDPOINT_PORT)
    return record


def dispatch_count(delegate_log: list) -> int:
    return sum(1 for e in delegate_log if "dispatch_started_at" in e)


def costs_zero(delegate_log: list) -> bool:
    for e in delegate_log:
        for key in ("estimated_cost_usd", "billed_cost_usd"):
            v = e.get(key)
            if v is not None:
                try:
                    if float(v) != 0.0:
                        return False
                except (TypeError, ValueError):
                    return False
    return True


def _persist_outcome(
    *,
    registry_path: Path,
    created_at: datetime,
    candidate_source: str | None,
    candidate_sha: str | None,
    evaluation: dict | None,
    verdict: dict,
    failure: str | None,
    prereg_commit: str,
    full_sha: str,
    sealed_sha: str,
    prompt_sha: str,
    dispatches: int,
    route_summary: dict,
) -> dict:
    from advisorai.research.cards import (
        ArtifactStatus,
        CandidateFactorArtifact,
        ExperimentArtifact,
        HypothesisCard,
        ValidationReport,
    )
    from advisorai.research.registry import ResearchRegistry

    registry = ResearchRegistry(registry_path)
    accepted = bool(verdict.get("accepted"))
    hypothesis = HypothesisCard(
        artifact_id=_uid("hypothesis"),
        created_at=created_at,
        economic_rationale=(
            "Time-series momentum scaled by volatility (Moskowitz, Ouellette "
            "& Pedersen 2012, citation-only) implemented by upstream Hermes "
            "as score(series, calendar, idx) = mom/vol per the demonstrator "
            "CANDIDATE_SPEC on the qualified SPY/TLT panel."
        ),
        universe=(
            "SPY, TLT daily ETF bars (I5-BARS frozen snapshot "
            "etf-daily-2015-2025-v1 sealed <=2022-12-31)"
        ),
        horizon=(
            "daily bars; sign hit-rate vs next-bar (adj_close-open) from the "
            "verbatim I6-QUALREPLAY #447 rule"
        ),
        point_in_time_inputs=(
            "PIT-sliced close series up to the decision bar; trailing "
            "lookbacks idx-21, idx-252, 60 daily returns",
        ),
        baseline=(
            "bounded-cycle momentum DSL ts_delta(close,open) hit rate per "
            "symbol from I6-QUALREPLAY #447"
        ),
        preregistered_plan=(
            f"{PREREG_DOC} at commit {prereg_commit}; single run, no sweep; "
            "gate verbatim from scripts/run_i6_qualreplay.py; accepted iff "
            "gate holds on BOTH SPY and TLT"
        ),
        failure_modes=(
            "rejected expectation: mom/vol sign unlikely to reach >=0.6 or "
            "beat baseline on SPY/TLT",
            "AAPL gap G1 omitted; G2-G7 inherited gaps",
        ),
        owner="i6-hermescand",
        budget=f"<={MAX_DISPATCHES} dispatches, $0 free route, retries 0",
        expires_at=datetime(2027, 6, 1, tzinfo=UTC),
        paper_card_ids=(),
    )
    hyp = registry.store(hypothesis, record_type="hypothesis")

    source_for_hash = candidate_source or f"hermes_failed:{failure}"
    status = ArtifactStatus.VALIDATED if accepted else ArtifactStatus.REJECTED
    factor = registry.store(
        CandidateFactorArtifact(
            artifact_id=_uid("factor:candidate"),
            created_at=created_at,
            dsl_ast_hash=_sha256_text(source_for_hash),
            dsl_source=candidate_source or f"# hermes candidate unavailable: {failure}\n",
            lineage=(
                "citation:DOI 10.1016/j.jfineco.2011.11.003 (citation-only)",
                f"hypothesis:{hyp.artifact_id}",
                f"hermes_artifact_sha256:{candidate_sha}",
                f"spec_sha256:{prompt_sha}",
                f"panel:etf-daily-2015-2025-v1 bars_sha256:{full_sha}",
                f"sealed_snapshot_sha256:{sealed_sha}",
                f"prereg_commit:{prereg_commit}",
            ),
            feature_versions=("paper-code-candidate-v1", "adj_close-as-close-v1"),
            lookbacks=(252, 60),
            universe="SPY,TLT-sealed<=2022-12-31",
            hypothesis_card_id=hyp.artifact_id,
            status=status,
        ),
        record_type="factor",
    )
    registry.link(hyp.artifact_id, factor.artifact_id, "hypothesis_proposes_factor")

    symbols = evaluation or {}
    metrics = {
        "outcome": "accepted" if accepted else "rejected",
        "gate": "approved per symbol iff rate > baseline_rate and rate >= 0.6; accepted iff BOTH SPY and TLT approved (verbatim from run_i6_qualreplay.py)",
        "hermes_artifact_sha256": str(candidate_sha),
        "prompt_sha256": prompt_sha,
        "dispatches_counted_at_dispatch": str(dispatches),
        "route": json.dumps(route_summary, sort_keys=True),
        "failure": str(failure),
        "data_window": "sealed bars <= 2022-12-31; 2023+ never scored",
        "trading_authority": "none",
        "promotion": "none",
        "prereg_commit": prereg_commit,
    }
    for sym in SYMBOLS:
        row = (symbols.get("symbols") or {}).get(sym) or {}
        metrics[f"{sym}_candidate_hit_rate"] = str(row.get("hit_rate"))
        metrics[f"{sym}_baseline_hit_rate"] = str(row.get("baseline_hit_rate"))
        metrics[f"{sym}_correct"] = str(row.get("correct"))
        metrics[f"{sym}_predictions"] = str(row.get("predictions"))
        metrics[f"{sym}_approved"] = str(row.get("approved"))
    experiment = registry.store(
        ExperimentArtifact(
            artifact_id=_uid("experiment:candidate"),
            created_at=created_at,
            candidate_id=factor.artifact_id,
            code_hash=_sha256_text(source_for_hash),
            data_snapshot_hash=sealed_sha,
            environment_hash=_sha256_text(
                f"{sys.version}|{PRIMARY_MODEL}|i6-hermescand-v1"
            ),
            windows=(f"sealed<={SEAL_END}",),
            metrics=metrics,
            trial_count=1,
            status=status,
        ),
        record_type="experiment",
    )
    registry.link(factor.artifact_id, experiment.artifact_id, "factor_tested_by_experiment")
    per_symbol_verdicts = {
        sym: bool(((symbols.get("symbols") or {}).get(sym) or {}).get("approved"))
        for sym in SYMBOLS
    }
    validation = registry.store(
        ValidationReport(
            artifact_id=_uid("validation:candidate"),
            created_at=created_at,
            experiment_id=experiment.artifact_id,
            leakage_check=(
                "candidate AST-validated host-side (never executed); "
                "executed only in no-network bwrap on PIT-sliced series "
                "(calendar[:idx+1], no future closes)"
            ),
            temporal_validation=(
                "bars sealed <= 2022-12-31 before any scoring; sign vs next "
                "bar only; 2023+ never read for scoring"
            ),
            multiple_testing="one preregistered candidate, one trial, no sweep/tuning",
            independent_replay=(
                f"hermes artifact sha256={candidate_sha}; sandbox_scores_sha256="
                f"{symbols.get('scores_sha256')}; baseline re-derived verbatim "
                "from #447 momentum DSL and asserted equal"
            ),
            stability="deterministic hit-rate rule on hash-pinned sealed panel",
            portfolio_incrementality="not assessed; no trading authority",
            approved=accepted,
            rationale=(
                "approved: gate passed on both SPY and TLT"
                if accepted
                else f"rejected: gate not passed on both symbols ({per_symbol_verdicts}; failure={failure})"
            ),
        ),
        record_type="validation",
    )
    registry.link(experiment.artifact_id, validation.artifact_id, "experiment_validated_by")

    fresh = ResearchRegistry(registry_path)
    proof = {}
    for label, rec in (
        ("hypothesis", hyp),
        ("factor", factor),
        ("experiment", experiment),
        ("validation", validation),
    ):
        got = fresh.get(rec.artifact_id)
        proof[label] = got is not None and str(got.artifact_id) == str(rec.artifact_id)
    return {
        "approved": accepted,
        "ids": {
            "hypothesis": str(hyp.artifact_id),
            "factor": str(factor.artifact_id),
            "experiment": str(experiment.artifact_id),
            "validation": str(validation.artifact_id),
        },
        "retrieval_proof": proof,
        "registry_counts": {
            t: fresh.count(t)
            for t in ("hypothesis", "factor", "experiment", "validation")
        },
    }


def _restart_retrieval(registry_path: Path, ids: dict[str, str]) -> dict:
    """Fresh Python process opens the registry and retrieves every id."""
    code = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "cfg = json.loads(sys.argv[1])\n"
        "sys.path.insert(0, cfg['src'])\n"
        "from uuid import UUID\n"
        "from advisorai.research.registry import ResearchRegistry\n"
        "reg = ResearchRegistry(Path(cfg['registry']))\n"
        "out = {}\n"
        "for k, i in cfg['ids'].items():\n"
        "    rec = reg.get(UUID(i))\n"
        "    out[k] = None if rec is None else {\n"
        "        'artifact_id': str(rec.artifact_id),\n"
        "        'status': getattr(getattr(rec, 'status', None), 'value', None),\n"
        "        'approved': getattr(rec, 'approved', None),\n"
        "    }\n"
        "print(json.dumps({'pid': __import__('os').getpid(), 'retrieved': out,\n"
        "    'counts': {t: reg.count(t) for t in ('hypothesis','factor','experiment','validation')}},\n"
        "    sort_keys=True))\n"
    )
    cfg = json.dumps({"src": str(ROOT / "src"), "registry": str(registry_path), "ids": ids})
    done = subprocess.run(
        [sys.executable, "-c", code, cfg], capture_output=True, text=True, timeout=120
    )
    if done.returncode != 0:
        raise RuntimeError(
            f"restart_retrieval_failed:exit={done.returncode}:{done.stderr[-300:]}"
        )
    return json.loads(done.stdout.strip().splitlines()[-1])


def run_hermescand(
    *,
    secrets_path: Path,
    hermes_venv: Path,
    hermes_clone: Path,
    snapshot_root: Path,
    state_dir: Path,
    evidence_out: Path,
    candidate_out: Path,
) -> dict:
    started = time.monotonic()
    created_at = datetime.now(UTC)
    e2e = _load_module("local_endpoint_e2e", ROOT / "scripts/run_local_endpoint_e2e.py")
    smoke = e2e._load_smoke_module()
    pcd = _load_module(
        "paper_code_demonstrator", ROOT / "scripts/run_paper_code_demonstrator.py"
    )

    bars_path = snapshot_root / "bars.json"
    full_sha = _streaming_sha256(bars_path)
    if full_sha != EXPECTED_BARS_SHA256:
        raise ValueError(f"bars sha256 mismatch: {full_sha} != {EXPECTED_BARS_SHA256}")
    raw = json.loads(bars_path.read_text())
    sealed = {
        symbol: [row for row in raw[symbol] if row["date"] <= SEAL_END]
        for symbol in SYMBOLS
    }
    sealed_root = state_dir / "sealed-snapshot"
    sealed_root.mkdir(parents=True, exist_ok=True)
    sealed_payload = json.dumps(sealed, sort_keys=True).encode()
    (sealed_root / "bars.json").write_bytes(sealed_payload)
    sealed_sha = hashlib.sha256(sealed_payload).hexdigest()
    if sealed_sha != EXPECTED_SEALED_SHA256:
        raise ValueError(
            f"sealed sha256 mismatch: {sealed_sha} != {EXPECTED_SEALED_SHA256}"
        )
    calendar = [row["date"] for row in sealed["SPY"]]
    assert calendar == [row["date"] for row in sealed["TLT"]]
    closes_for_sandbox = {
        sym: {row["date"]: row["adj_close"] for row in sealed[sym]} for sym in SYMBOLS
    }
    series = {
        sym: {
            "close": tuple(row["adj_close"] for row in sealed[sym]),
            "open": tuple(row["open"] for row in sealed[sym]),
        }
        for sym in SYMBOLS
    }

    registry_path = state_dir / "research.sqlite3"
    # #447 rejects must already be reconstructed in the shared registry.
    from advisorai.research.registry import ResearchRegistry

    qr_result = json.loads(
        (ROOT / "docs/evidence/i6-qualreplay-result-2026-12-30.json").read_text()
    )
    qr_ids: dict[str, str] = {}
    qr_replay_ids: dict[str, str] = {}
    reg0 = ResearchRegistry(registry_path)
    for item in qr_result["bounded_cycle_pair"]:
        rec = reg0.get(UUID(item["experiment_id"]))
        if rec is None or getattr(rec.status, "value", None) != "rejected":
            raise RuntimeError(
                "qualreplay_rejects_not_reconstructed: run scripts/run_i6_qualreplay.py "
                f"--state-dir {state_dir} before dispatch (missing {item['experiment_id']})"
            )
        qr_ids[f"qualreplay:{item['symbol']}:{item['candidate']}"] = item["experiment_id"]
    for e in qr_result["replay"]["exposures"]:
        rec = reg0.get(UUID(e["experiment_id"]))
        if rec is None or getattr(rec.status, "value", None) != "proposed":
            raise RuntimeError(
                f"qualreplay_replay_unexpected: {e['symbol']} {e['experiment_id']} "
                f"status={getattr(getattr(rec, 'status', None), 'value', None)}"
            )
        qr_replay_ids[f"qualreplay-replay:{e['symbol']}"] = e["experiment_id"]

    packet = build_packet_for(pcd, full_sha, sealed_sha)
    prompt = pcd.build_hermes_prompt(packet)
    prompt_sha = _sha256_text(prompt)

    prereg_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "item": "I6-HERMESCAND",
        "started_at": created_at.isoformat(),
        "status": "preregistered",
        "preregistration": {
            "doc": PREREG_DOC,
            "prereg_commit": prereg_commit,
            "written_before_first_dispatch": True,
            "candidate_spec_sha256": _sha256_text(pcd.CANDIDATE_SPEC),
            "prompt_sha256": prompt_sha,
            "prompt_template": "verbatim build_hermes_prompt from scripts/run_paper_code_demonstrator.py",
            "packet": packet,
            "gate": "verbatim scripts/run_i6_qualreplay.py: rate > baseline_rate and rate >= 0.6 per symbol; ACCEPTED iff both SPY and TLT approved",
            "expected_outcome": "REJECTED",
            "no_sweep": True,
        },
        "labels": {
            "model": "REAL upstream Hermes Agent via canonical local endpoint (free-first chain, direct streaming, isolated netns relay)",
            "candidate_code": "REAL Hermes artifact, AST-validated host-side, executed only in no-network bwrap",
            "panel": "REAL hash-pinned I5-BARS SPY/TLT snapshot sealed <= 2022-12-31",
        },
        "bounds": {
            "max_dispatches_counted_at_dispatch": MAX_DISPATCHES,
            "max_legs": MAX_LEGS,
            "spacing_seconds_min": SPACING_SECONDS,
            "api_max_retries": 0,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "hermes_wall_seconds_per_leg": HERMES_WALL_SECONDS,
            "primary_model": PRIMARY_MODEL,
            "fallback_chain": list(FALLBACK_CHAIN),
            "endpoint": "127.0.0.1:4000 direct streaming (canonical local endpoint)",
            "budget_approved": False,
            "cost_caps_usd": [0.01, 0.01],
        },
        "panel": {
            "full_snapshot_sha256": full_sha,
            "sealed_snapshot_sha256": sealed_sha,
            "seal_end": SEAL_END,
            "symbols": list(SYMBOLS),
            "rows_per_symbol": {s: len(sealed[s]) for s in SYMBOLS},
            "date_span": [calendar[0], calendar[-1]],
            "gaps": [
                "G1 AAPL bars absent (leg omitted, not fabricated)",
                "G2-G7 inherited from I5-BARS #425",
            ],
        },
        "cpu_only_env": {
            "CUDA_VISIBLE_DEVICES": os.environ.get("CUDA_VISIBLE_DEVICES"),
            "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS"),
            "MKL_NUM_THREADS": os.environ.get("MKL_NUM_THREADS"),
            "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS"),
        },
        "qualreplay_state": {
            "bounded_cycle_experiments_rejected": qr_ids,
            "replay_exposures_present_proposed": qr_replay_ids,
            "note": (
                "#447 bounded-cycle pair experiments are rejected; #447 replay "
                "exposure experiments are present as proposed (run_replay records "
                "replay research measurements as proposed, not accepted/rejected)"
            ),
        },
    }
    evidence_out.parent.mkdir(parents=True, exist_ok=True)
    evidence_out.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=float) + "\n",
        encoding="utf-8",
    )
    (state_dir / "prereg-snapshot.json").write_text(
        json.dumps(
            {
                "prereg_commit": prereg_commit,
                "prompt_sha256": prompt_sha,
                "written_at": datetime.now(UTC).isoformat(),
            },
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )

    delegate_log: list[dict] = []
    pacing = e2e._PacingState(cap=MAX_DISPATCHES)
    secret_values: list[str] = []
    candidate_source: str | None = None
    candidate_sha: str | None = None
    sandbox_record: dict | None = None
    evaluation: dict | None = None
    verdict: dict = {"accepted": False, "symbols": {}}
    failure: str | None = None
    legs: list[dict] = []
    dispatches = 0
    route_summary: dict = {}
    try:
        real_key, key_source = smoke._resolve_openrouter_key(secrets_path)
        secret_values.append(real_key)
        evidence["credential_source_name"] = key_source
        plaintexts = e2e.mint_tokens(
            ROOT / ".advisorai-coord" / "local-endpoint-e2e.tokens.json"
        )
        secret_values.extend(plaintexts.values())
        if port_open(e2e.ENDPOINT_PORT):
            raise RuntimeError("transport:port_4000_already_in_use_before_start")

        for leg_no in range(1, MAX_LEGS + 1):
            leg_label = f"hermes-leg{leg_no}"
            work = state_dir / "work" / f"leg{leg_no}"
            work.mkdir(parents=True, exist_ok=True)
            if leg_no > 1:
                evidence[f"port_4000_free_before_leg{leg_no}"] = not port_open(
                    e2e.ENDPOINT_PORT
                )
            leg_record = run_endpoint_leg(
                e2e=e2e,
                smoke=smoke,
                plaintexts=plaintexts,
                real_key=real_key,
                hermes_venv=hermes_venv,
                hermes_clone=hermes_clone,
                work=work,
                pacing=pacing,
                delegate_log=delegate_log,
                leg_label=leg_label,
                prompt=prompt,
            )
            hermes_rec = leg_record.get("hermes") or {}
            cand = hermes_rec.pop("candidate_source", None)
            dispatches = dispatch_count(delegate_log)
            legs.append(
                {
                    **leg_record,
                    "hermes_dispatches_sofar": dispatches,
                    "hermes_candidate_source_retained": cand is not None,
                }
            )
            if not costs_zero(delegate_log):
                failure = "nonzero_upstream_cost_observed"
                break
            if cand:
                candidate_source = str(cand)
                candidate_sha = str(hermes_rec.get("artifact_sha256"))
                break
            detail = str(
                leg_record.get("failure")
                or hermes_rec.get("failure")
                or hermes_rec.get("validator")
                or "hermes_artifact_missing"
            )
            failure = f"hermes_leg{leg_no}_failed:{detail}"[:500]
            low = detail.lower()
            if any(t in low for t in ("429", "quota", "rate_limit", "rate limit")):
                failure = f"upstream_quota_or_429_stop:{detail}"[:500]
                break
            if dispatches + MIN_LEG2_DISPATCH_HEADROOM > MAX_DISPATCHES:
                failure = f"hermes_failed_no_headroom:{detail}"[:500]
                break

        evidence["legs"] = legs
        evidence["dispatches_counted_at_dispatch"] = dispatches
        evidence["upstream_attempts_pacing"] = pacing.upstream_attempts
        evidence["spend_zero_verified"] = costs_zero(delegate_log)
        evidence["delegate_log"] = [
            {k: v for k, v in e.items() if k != "user_contents"} for e in delegate_log
        ]
        for e in delegate_log:
            if e.get("actual_model"):
                route_summary.setdefault("actual_models", []).append(e.get("actual_model"))
                route_summary.setdefault("actual_gateways", []).append(
                    e.get("actual_gateway")
                )
                route_summary.setdefault("requested_route_models", []).append(
                    e.get("requested_route_model")
                )
        route_summary = {
            k: sorted({str(x) for x in v})
            for k, v in route_summary.items()
        }
        evidence["route_summary"] = route_summary
        if candidate_source is None:
            raise RuntimeError(failure or "hermes_failed:artifact_missing")
        if not costs_zero(delegate_log):
            raise RuntimeError("nonzero_upstream_cost_observed")

        pcd.validate_candidate_source(candidate_source)
        from advisorai.research.autoresearch import require_valid_candidate

        require_valid_candidate(candidate_source)
        evidence["candidate_ast_validation"] = "passed"
        candidate_out.parent.mkdir(parents=True, exist_ok=True)
        candidate_out.write_text(candidate_source, encoding="utf-8")

        sandbox_record = run_sandbox_evaluation(
            candidate_source=candidate_source,
            calendar=calendar,
            closes=closes_for_sandbox,
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            work=state_dir / "work" / "eval",
            pcd=pcd,
        )
        scores = sandbox_record.pop("scores", {}) or {}
        evidence["sandbox_evaluation"] = {
            **sandbox_record,
            "scores_sha256": _sha256_text(json.dumps(scores, sort_keys=True)),
            "score_counts": {s: len(scores.get(s) or {}) for s in SYMBOLS},
        }
        if sandbox_record.get("status") != "completed":
            raise RuntimeError(
                f"sandbox_eval_failed:{sandbox_record.get('failure')}"
            )

        per_symbol: dict[str, dict] = {}
        for sym in SYMBOLS:
            base_rate, base_correct, base_total = _hit_rate_dsl(
                MOMENTUM_DSL, series[sym]
            )
            if base_rate != EXPECTED_BASELINE[sym]:
                raise RuntimeError(
                    f"baseline_mismatch:{sym}:{base_rate}!={EXPECTED_BASELINE[sym]}"
                )
            rate, correct, total = _hit_rate_candidate(
                scores.get(sym) or {}, series[sym], calendar
            )
            approved = float(rate) > float(base_rate) and float(rate) >= 0.6
            per_symbol[sym] = {
                "hit_rate": rate,
                "correct": correct,
                "predictions": total,
                "baseline_hit_rate": base_rate,
                "baseline_correct": base_correct,
                "baseline_predictions": base_total,
                "approved": approved,
            }
        accepted = all(per_symbol[s]["approved"] for s in SYMBOLS)
        verdict = {"accepted": accepted, "symbols": per_symbol}
        evaluation = {
            "symbols": per_symbol,
            "scores_sha256": evidence["sandbox_evaluation"]["scores_sha256"],
        }
        evidence["evaluation"] = evaluation
        evidence["verdict"] = verdict
        evidence["outcome"] = "accepted" if accepted else "rejected"
        evidence["status"] = "completed"
        failure = None
    except Exception as exc:
        failure = failure or f"{type(exc).__name__}: {exc}"[:500]
        evidence["failure"] = failure
        evidence["status"] = "failed_workflow"
        evidence["outcome"] = "rejected"
    finally:
        try:
            persistence = _persist_outcome(
                registry_path=registry_path,
                created_at=created_at,
                candidate_source=candidate_source,
                candidate_sha=candidate_sha,
                evaluation=evaluation,
                verdict=verdict,
                failure=failure,
                prereg_commit=prereg_commit,
                full_sha=full_sha,
                sealed_sha=sealed_sha,
                prompt_sha=prompt_sha,
                dispatches=dispatches,
                route_summary=route_summary,
            )
            evidence["persistence"] = persistence
            ids = dict(qr_ids)
            ids.update(qr_replay_ids)
            ids.update({f"hermescand:{k}": v for k, v in persistence["ids"].items()})
            evidence["restart_retrieval"] = _restart_retrieval(registry_path, ids)
        except Exception as exc:
            evidence["persistence_failure"] = f"{type(exc).__name__}: {exc}"[:500]
        evidence["elapsed_seconds"] = round(time.monotonic() - started, 3)
        evidence["finished_at"] = datetime.now(UTC).isoformat()
        evidence["port_4000_free_at_end"] = not port_open(4000)
        blob = json.dumps(evidence, sort_keys=True, default=float)
        leaked = [s for s in secret_values if s and s in blob]
        evidence["secret_values_absent_from_evidence"] = not leaked
        evidence_out.write_text(
            json.dumps(evidence, indent=2, sort_keys=True, default=float) + "\n",
            encoding="utf-8",
        )
    return evidence


def _check_serial_env() -> None:
    expected = {
        "CUDA_VISIBLE_DEVICES": "",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    for key, val in expected.items():
        if os.environ.get(key) != val:
            raise SystemExit(
                f"refused: serial env required {key}={val!r}, got {os.environ.get(key)!r}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets-path",
        type=Path,
        default=Path("/mnt/c/projects/advisorai-v3/secrets.env"),
    )
    parser.add_argument(
        "--hermes-venv",
        type=Path,
        default=Path("/home/maaro/omp-campaign3-data/hermes-smoke-venv"),
    )
    parser.add_argument(
        "--hermes-clone",
        type=Path,
        default=Path.home() / "advisorai-external" / "hermes-agent",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=Path.home() / "private-advisorai-data" / "etf-daily-2015-2025-v1",
    )
    parser.add_argument(
        "--state-dir", type=Path, default=ROOT / "var" / "i6-hermescand"
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs" / "evidence" / "i6-hermescand-2026-12-31.json",
    )
    parser.add_argument(
        "--candidate-out",
        type=Path,
        default=ROOT / "docs" / "evidence" / "i6-hermescand-candidate-2026-12-31.py",
    )
    args = parser.parse_args(argv)
    if os.environ.get("ADVISORAI_RUN_I6_HERMESCAND") != "1":
        print(
            "refused: set ADVISORAI_RUN_I6_HERMESCAND=1 to run the I6-HERMESCAND slice"
        )
        return 2
    _check_serial_env()
    for name, path in (
        ("hermes_venv", args.hermes_venv),
        ("hermes_clone", args.hermes_clone),
        ("snapshot", args.snapshot),
    ):
        if not path.is_dir():
            print(f"refused: {name} missing: {path}")
            return 2
    state_dir = args.state_dir if args.state_dir.is_absolute() else (ROOT / args.state_dir)
    if (
        state_dir == (ROOT / "var" / "advisorai").resolve()
        or (ROOT / "var" / "advisorai").resolve() in state_dir.resolve().parents
    ):
        raise ValueError("state must stay outside var/advisorai")
    evidence = run_hermescand(
        secrets_path=args.secrets_path,
        hermes_venv=args.hermes_venv,
        hermes_clone=args.hermes_clone,
        snapshot_root=args.snapshot.resolve(),
        state_dir=state_dir.resolve(),
        evidence_out=args.evidence_out.resolve(),
        candidate_out=args.candidate_out.resolve(),
    )
    summary = {
        k: evidence.get(k)
        for k in (
            "status",
            "outcome",
            "failure",
            "dispatches_counted_at_dispatch",
            "spend_zero_verified",
            "elapsed_seconds",
            "port_4000_free_at_end",
            "secret_values_absent_from_evidence",
        )
    }
    if isinstance(evidence.get("persistence"), dict):
        summary["persistence"] = evidence["persistence"]
    if isinstance(evidence.get("evaluation"), dict):
        summary["evaluation"] = evidence["evaluation"]
    print(json.dumps(summary, sort_keys=True, default=str))
    return 0 if evidence.get("persistence") else 1


if __name__ == "__main__":
    raise SystemExit(main())
