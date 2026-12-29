"""Paper-to-code workflow demo via the canonical local endpoint (bounded, $0).

Flow (one candidate, preregistered before any model call):

1. Method summary + hypothesis recorded in the evidence header BEFORE the
   Hermes call (expected sign, horizon, informative campaign gates).
2. Hermes (upstream, bwrap) implements candidate ``score(frame, symbol, idx)``
   code through the shipped canonical local endpoint with direct streaming
   (#326 buffered SSE, proven #343/#344/#345 and clean 2-turn #347), the
   super-vl primary, ``max_output_tokens=8192``, retries 0. Endpoint and
   relay are stopped between legs and the port is verified free.
3. The candidate artifact is AST-validated on the host (never executed on
   the host), then executed ONLY inside a no-network bwrap sandbox over a
   PIT-sliced v2 FeatureFrame payload, and checked against a host-side
   reference implementation of the preregistered spec (spec fidelity).
4. Scores are evaluated with the frozen #276 accounting on dev folds
   <=2022 against incumbent ``mom12_1`` and EW buy-and-hold.
5. Verdict keep/discard per the preregistered campaign gates
   (``CampaignSpec`` adjusted IC floor, incumbent delta, fold wins).
   Informative-only: NO promotion either way (validation ``approved``
   stays False; factor/experiment stay REJECTED).

Method (described in my own words; no copyrighted text is reproduced):
short-term reversal. In the public literature (Jegadeesh 1990, Journal of
Financial Economics) stocks' returns show a predictable pattern at a
one-month horizon: names that fell over the recent month tend, on average,
to rebound relative to names that rose. This demo operationalizes that as
a cross-sectional score: the negative of each name's trailing 21-trading-day
return, scaled by its 20-day realized volatility (v2 frame field), so the
ranking favors the biggest recent losers per unit of recent volatility.
Repo-local prior measurements on this same viewed dev window are recorded
in the preregistration (pure rev21 IC +0.0087 in #276; a vol-scaled clipped
1-5d reversal refinement at IC 0.02088 discarded in campaign 2): this
21-day vol-scaled definition is a distinct preregistered refinement, the
window is viewed/survivorship-biased, and the gates are unchanged.

Bounds: <=6 upstream dispatches counted at dispatch, >=20 s spacing
(enforced in the shared pacing delegate from run_local_endpoint_e2e),
retries 0, $0 verified after every leg, CPU-only serial (caller sets
CUDA_VISIBLE_DEVICES="" / thread caps / nice). Gate:
``ADVISORAI_RUN_PAPER_TO_CODE=1``. Secret handling is inherited from the
endpoint harness: the OpenRouter key is resolved via CredentialResolver
(LITELLM scope) host-side only, minted endpoint tokens stay in-process,
and a secret-absence scan gates the evidence write.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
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

SCHEMA = "advisorai.paper-to-code-endpoint/v1"
MAX_DISPATCHES = 6
MAX_LEGS = 2
HERMES_WALL_SECONDS = 240
MIN_LEG2_DISPATCH_HEADROOM = 3  # leg 2 needs room for its 2 turns
PRIMARY_MODEL = "nvidia/nemotron-3.5-super-vl:free"
FALLBACK_CHAIN = (PRIMARY_MODEL, "liquid/lfm-3-1.7b:free")
SPACING_SECONDS = 20.0
_NS = "paper-to-code-endpoint-v1"

METHOD_SUMMARY_OWN_WORDS = (
    "Short-term reversal, in my own words: over a one-month horizon, stocks "
    "that have just fallen tend to bounce back relative to stocks that have "
    "just risen (the one-month reversal pattern documented publicly by "
    "Jegadeesh, 1990, Journal of Financial Economics, and related work). "
    "Operationalization preregistered here: rank each name by the negative "
    "of its trailing 21-trading-day return divided by its 20-day realized "
    "volatility from the v2 FeatureFrame; a high score marks a big recent "
    "loser (per unit of recent volatility) that the hypothesis predicts "
    "will outperform next week. No paper text is reproduced; the formula "
    "below is this demo's own preregistered definition."
)

CANDIDATE_SPEC = (
    "Implement ONE top-level def score(frame, symbol, idx) -> float | None. "
    "frame is a PIT-sliced v2 FeatureFrame payload (plain dict of tuples "
    "under MappingProxyType; no row beyond idx exists): "
    "frame['close'][symbol] and frame['realized_vol_20'][symbol] are tuples "
    "aligned with frame['calendar'], and frame['asof'][idx] is the decision "
    "date. EXACT definition: closes = frame['close'].get(symbol); if closes "
    "is None or idx < 21 or idx >= len(closes): return None. "
    "cur = closes[idx]; old = closes[idx - 21]; if cur is None or old is "
    "None or cur <= 0 or old <= 0 or not math.isfinite(cur) or not "
    "math.isfinite(old): return None. vols = frame['realized_vol_20'].get(symbol); "
    "if vols is None or idx >= len(vols): return None. vol = vols[idx]; if vol "
    "is None or vol <= 0 or not math.isfinite(vol): return None. "
    "ret21 = cur / old - 1. Return -ret21 / vol. "
    "Constraints: import math only; pure function; no I/O, no network, no "
    "randomness, no time, no globals mutated; return None on insufficient data."
)

EXPECTED_SIGN = "positive: higher score (bigger recent loser per unit vol) predicts higher next-week relative return; pooled rank IC > 0"
HORIZON = "weekly signals on dev folds 2016-2022, next-open execution, 1-week holding (frozen #276 accounting via autoresearch evaluator)"


def _uid(kind: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"{_NS}:{kind}")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"module_load_failed:{path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_e2e():
    return _load_module("local_endpoint_e2e", ROOT / "scripts" / "run_local_endpoint_e2e.py")


def load_demonstrator():
    return _load_module("paper_code_demonstrator", ROOT / "scripts" / "run_paper_code_demonstrator.py")


def campaign_gates() -> dict:
    """Informative-only keep gates from the frozen CampaignSpec."""
    from advisorai.research.autoresearch import CampaignSpec

    spec = CampaignSpec()
    return {
        "source": "advisorai.research.autoresearch.CampaignSpec (frozen; informative-only here, no promotion)",
        "pooled_ic_min_attempt0": spec.adjusted_ic_min(0),
        "min_delta_vs_incumbent_mom12_1_pooled_ic": spec.min_delta,
        "min_fold_wins_vs_ew": spec.min_fold_wins,
        "n_folds": len(spec.dev_years),
        "dev_years": list(spec.dev_years),
        "window_end": spec.window_end,
    }


def gate_verdict(candidate_ic, incumbent_ic, fold_wins, gates: dict) -> dict:
    """Pure keep/discard decision per preregistered campaign gates."""
    ic = candidate_ic
    legs = {
        "pooled_ic_ge_adjusted_min": bool(ic is not None and ic >= gates["pooled_ic_min_attempt0"]),
        "delta_vs_incumbent_ge_min": bool(
            ic is not None and incumbent_ic is not None
            and (ic - incumbent_ic) >= gates["min_delta_vs_incumbent_mom12_1_pooled_ic"]
        ),
        "fold_wins_ge_min": bool(fold_wins is not None and fold_wins >= gates["min_fold_wins_vs_ew"]),
    }
    return {"legs": legs, "keep": all(legs.values())}


def classify_failure(stage: str, detail: str, leg_record: dict | None = None) -> dict:
    """ATT13-style per-leg attribution: transport / adapter / model / sandbox."""
    text = (detail or "").lower()
    if stage == "gate":
        category = "gate"
    elif stage == "sandbox":
        category = "sandbox"
    elif any(t in text for t in (
        "relay", "endpoint_not_ready", "connect", "socket", "timeout",
        "cap_exhausted", "e2e_upstream_cap", "port",
    )):
        category = "transport"
    elif any(t in text for t in (
        "malformed_typed_json", "invalid_tool_arguments", "tool_call",
        "orphan_tool_result", "unanswered_tool_call",
    )) and "invalid_tool_arguments" not in text:
        category = "adapter"
    else:
        category = "model"
    if "invalid_tool_arguments" in text:
        category = "model"  # schema-invalid tool args are model output defects
    if stage == "candidate":
        category = "model"
    return {"stage": stage, "category": category, "detail": (detail or "")[:500]}


def reference_scores(frame_payload: dict, signals: list[str]) -> dict:
    """Host-side reference implementation of the preregistered spec.

    Scores only; candidate code is never executed on the host. Used for
    spec-fidelity comparison against sandbox-produced scores.
    """
    calendar = list(frame_payload["calendar"])
    idx_of = {d: i for i, d in enumerate(calendar)}
    out: dict[str, dict[str, float]] = {}
    for sym in frame_payload["symbols"]:
        closes = frame_payload["close"].get(sym) or []
        vols = frame_payload["realized_vol_20"].get(sym) or []
        row: dict[str, float] = {}
        for sig in signals:
            idx = idx_of[sig]
            if idx < 21 or idx >= len(closes) or idx >= len(vols):
                continue
            cur, old, vol = closes[idx], closes[idx - 21], vols[idx]
            if cur is None or old is None or vol is None:
                continue
            if cur <= 0 or old <= 0 or vol <= 0:
                continue
            if not (math.isfinite(cur) and math.isfinite(old) and math.isfinite(vol)):
                continue
            row[sig] = -(cur / old - 1.0) / vol
        out[sym] = row
    return out


def spec_fidelity(candidate_scores: dict, reference: dict, *, tol: float = 1e-9) -> dict:
    compared = 0
    max_abs_diff = 0.0
    mismatches = 0
    for sym, ref_row in reference.items():
        cand_row = candidate_scores.get(sym) or {}
        for sig, ref_v in ref_row.items():
            if sig not in cand_row:
                mismatches += 1
                continue
            compared += 1
            diff = abs(float(cand_row[sig]) - ref_v)
            max_abs_diff = max(max_abs_diff, diff)
            if diff > tol:
                mismatches += 1
    extra = sum(
        1 for sym, row in candidate_scores.items()
        for sig in row if sig not in (reference.get(sym) or {})
    )
    return {
        "compared_pairs": compared,
        "mismatches": mismatches,
        "extra_candidate_scores": extra,
        "max_abs_diff": max_abs_diff,
        "tolerance": tol,
        "match": mismatches == 0 and extra == 0 and compared > 0,
    }


def build_hermes_prompt() -> str:
    return (
        "Bounded coding task. Use the write_file tool exactly once to write "
        "/sandbox/candidate.py implementing the specification below exactly. "
        "Use no other tool. Then reply with the single word done.\n"
        f"Specification: {CANDIDATE_SPEC}\n"
    )


def port_open(port: int = 4000) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(2.0)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def run_hermes_leg_once(
    *,
    e2e,
    smoke,
    hermes_token: str,
    hermes_venv: Path,
    hermes_clone: Path,
    work: Path,
    wall_seconds: int = HERMES_WALL_SECONDS,
) -> dict:
    """One Hermes leg via the canonical endpoint, direct streaming.

    Modeled on run_local_endpoint_e2e.run_hermes_leg (direct-streaming):
    host relay publishes the real endpoint TCP port on one UDS bound into
    bwrap; inner shim republishes on sandbox loopback. Artifact:
    /sandbox/candidate.py. Host AST validation only; never executes it.
    """
    result: dict[str, object] = {"status": "not_run"}
    sandbox_dir = work / "sandbox"
    (sandbox_dir / "hermes-home").mkdir(parents=True, exist_ok=True)
    (sandbox_dir / "tmp").mkdir(parents=True, exist_ok=True)
    relay_proc = None
    uds_path: Path | None = None
    try:
        result["streaming"] = {
            "mode": "direct_endpoint_buffered_sse",
            "shim_used": False,
            "relay_target": f"{e2e.ENDPOINT_HOST}:{e2e.ENDPOINT_PORT}",
            "hermes_wall_seconds_cap": wall_seconds,
        }
        inner_port = e2e._free_port()
        inner_base = f"http://127.0.0.1:{inner_port}/v1"
        (sandbox_dir / "hermes-home" / "config.yaml").write_text(
            e2e.hermes_config(inner_base), encoding="utf-8"
        )
        (sandbox_dir / "packet.json").write_text(
            json.dumps(
                {
                    "method_summary_own_words": METHOD_SUMMARY_OWN_WORDS,
                    "specification": CANDIDATE_SPEC,
                    "expected_sign": EXPECTED_SIGN,
                    "horizon": HORIZON,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        relay_src = ROOT / "src" / "advisorai" / "capabilities" / "loopback_relay.py"
        (sandbox_dir / "loopback_relay.py").write_text(relay_src.read_text(encoding="utf-8"), encoding="utf-8")
        relay_core = smoke._relay_core()
        uds_path = relay_core.make_short_uds_path()
        relay_log_path = work / "relay.log"
        with relay_log_path.open("w", encoding="utf-8") as log_fh:
            relay_proc = subprocess.Popen(
                [sys.executable, "-u", str(ROOT / "scripts" / "loopback_relay.py"),
                 "--uds", str(uds_path), "--tcp-host", e2e.ENDPOINT_HOST,
                 "--tcp-port", str(e2e.ENDPOINT_PORT)],
                stdout=log_fh, stderr=subprocess.STDOUT, text=True,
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
                if relay_log_path.is_file() else ""
            )
            raise RuntimeError(
                f"endpoint_relay_not_ready:exit={relay_proc.poll()}:log_tail={' '.join(_tail.split())[-300:]}"
            )

        child_env = smoke.build_child_env(synthetic_key=hermes_token, proxy_base_url=inner_base)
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
                hermes_venv=hermes_venv, hermes_clone=hermes_clone,
                sandbox_dir=sandbox_dir, child_env=env,
                inner_argv=[str(hermes_venv / "bin" / "python"), "-c", code],
                **bwrap_kwargs,
            )
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                raise RuntimeError(f"probe_failed:exit={proc.returncode}:{proc.stderr[-300:]}")
            return json.loads(proc.stdout.strip().splitlines()[-1])

        env_report = bwrap_probe(smoke._ENV_PROBE_CODE)
        result["child_env_names"] = sorted(env_report["env"])
        result["isolation_probe"] = bwrap_probe(
            e2e._ISOLATION_PROBE_CODE, {"E2E_INNER_PORT": str(inner_port)}
        )

        prompt = build_hermes_prompt()
        result["prompt_sha256"] = e2e._sha256_text(prompt)
        result["hermes_config_model"] = e2e.ALIAS
        hermes_argv = [
            str(hermes_venv / "bin" / "hermes"), "-z", prompt, "--provider", "custom",
            "-m", e2e.ALIAS, "-t", "file", "--usage-file", "/sandbox/usage.json",
        ]
        hermes_env = dict(child_env)
        hermes_env.update({
            "HERMES_API_TIMEOUT": "900",
            "HERMES_STREAM_READ_TIMEOUT": "900",
            "HERMES_STREAM_STALE_TIMEOUT": "900",
        })
        cmd = smoke.build_bwrap_command(
            hermes_venv=hermes_venv, hermes_clone=hermes_clone, sandbox_dir=sandbox_dir,
            child_env=hermes_env, inner_argv=hermes_argv, **bwrap_kwargs,
        )
        result["bwrap_net_unshared"] = "--share-net" not in cmd
        started = time.monotonic()
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=wall_seconds)
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        result["exit_code"] = completed.returncode
        result["stdout_tail"] = completed.stdout[-300:]
        result["stderr_tail"] = completed.stderr[-800:]
        usage_path = sandbox_dir / "usage.json"
        usage = (
            json.loads(usage_path.read_text(encoding="utf-8")) if usage_path.is_file() else {}
        )
        result["usage"] = {
            k: usage.get(k)
            for k in (
                "api_calls", "input_tokens", "output_tokens", "total_tokens",
                "estimated_cost_usd", "cost_status", "model", "completed", "failed",
            )
        }
        artifact = sandbox_dir / "candidate.py"
        if artifact.is_file():
            raw = artifact.read_text(encoding="utf-8")
            result["artifact_sha256"] = e2e._sha256_text(raw)
            result["candidate_source"] = raw
            result["validator"] = "passed_pending_ast"
        else:
            result["validator"] = "failed:hermes_artifact_missing"
        result["status"] = "completed" if result.get("validator") == "passed_pending_ast" else "failed"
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
) -> dict:
    """Start endpoint, auth probes (no upstream), one Hermes leg, stop endpoint."""
    from advisorai.api.local_endpoint import create_local_endpoint_app, load_agent_tokens
    from advisorai.gateway.core import GatewayRecorder
    from advisorai.ports import GenerationBudget

    tokens_path = ROOT / ".advisorai-coord" / "local-endpoint-e2e.tokens.json"
    tokens = load_agent_tokens(tokens_path)
    budget = GenerationBudget(
        max_output_tokens=8192, max_expected_cost_usd=0.01,
        max_billed_cost_usd=0.01, timeout_seconds=120, maximum_attempts=1,
    )
    delegate, _free, _cache = e2e.build_delegate(
        smoke, api_key=real_key, work=work, primary_model=PRIMARY_MODEL,
        chain=FALLBACK_CHAIN, pacing=pacing, log=delegate_log,
    )
    app = create_local_endpoint_app(
        tokens=tokens, gateway=delegate, recorder=GatewayRecorder(),
        budget_approved=False, host=e2e.ENDPOINT_HOST, port=e2e.ENDPOINT_PORT,
        generation_budget=budget,
    )
    server, thread = e2e.start_endpoint(app)
    record: dict[str, object] = {"leg": leg_label, "endpoint_stopped": False}
    try:
        if not e2e.wait_ready(plaintexts["e2e-curl"]):
            raise RuntimeError("endpoint_not_ready")
        record["endpoint_started"] = True
        s401, b401 = e2e.http_json("GET", "/v1/models", token="adv_local_wrong-token-e2e")
        s200, b200 = e2e.http_json("GET", "/v1/models", token=plaintexts["e2e-curl"])
        models = b200.get("data", []) if isinstance(b200, dict) else []
        paid_status, _paid = e2e.http_json(
            "POST", "/v1/chat/completions", token=plaintexts["e2e-curl"],
            body={"model": "advisor-paid", "messages": [{"role": "user", "content": "paid probe"}]},
        )
        record["auth"] = {
            "wrong_token_status": s401,
            "wrong_token_code": (b401.get("error") or {}).get("code") if isinstance(b401, dict) else None,
            "correct_token_status": s200,
            "visible_aliases": [m.get("id") for m in models if isinstance(m, dict)],
            "all_paid_false": all(m.get("paid") is False for m in models if isinstance(m, dict)),
            "budget_approved": False,
            "paid_probe_status": paid_status,
        }
        pacing.label = leg_label
        record["hermes"] = run_hermes_leg_once(
            e2e=e2e, smoke=smoke, hermes_token=plaintexts["e2e-hermes"],
            hermes_venv=hermes_venv, hermes_clone=hermes_clone, work=work,
        )
    except Exception as exc:
        record["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        e2e.stop_endpoint(server, thread)
        record["endpoint_stopped"] = True
        record["port_4000_free_after_stop"] = not port_open(e2e.ENDPOINT_PORT)
    return record


def dispatch_count(delegate_log: list) -> int:
    """Dispatches counted at dispatch (entry appended at dispatch start)."""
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
    candidate_source: str | None,
    candidate_sha: str | None,
    evaluation: dict | None,
    verdict: dict | None,
    failure: str | None,
    created_at: datetime,
    gates: dict,
    hermes_sha: str | None,
    fidelity: dict | None,
):
    """Research Brain persistence; approved=False always (no promotion)."""
    from advisorai.research.cards import (
        ArtifactStatus,
        CandidateFactorArtifact,
        ExperimentArtifact,
        HypothesisCard,
        ValidationReport,
    )
    from advisorai.research.registry import ResearchRegistry

    registry = ResearchRegistry(registry_path)
    hypothesis = HypothesisCard(
        artifact_id=_uid("hypothesis"),
        created_at=created_at,
        economic_rationale=(
            "One-month reversal (Jegadeesh 1990 pattern, described in own "
            "words in evidence): recent losers rebound. Score = "
            "-(21d return)/(20d realized vol) on the v2 frame."
        ),
        universe="qlib 105-ticker daily equity universe (HIGH survivorship "
        "bias, carried from #262/#276); dev folds 2016-2022 only",
        horizon="weekly signal, next-open execution, 1-week holding (#276 accounting)",
        point_in_time_inputs=("close at idx and idx-21, realized_vol_20 at idx (all <= idx)",),
        baseline="mom12_1 incumbent + EW buy-and-hold under identical #276 accounting",
        preregistered_plan=(
            "Exact CANDIDATE_SPEC in evidence preregistration (sha256 recorded "
            "before Hermes call). Gates informative-only: CampaignSpec pooled "
            "IC >= 0.03 at attempt 0, delta >= incumbent+0.005, >=4/7 fold wins "
            "vs EW. No promotion regardless of outcome."
        ),
        failure_modes=(
            "prior pure rev21 IC +0.0087 and 1-5d vol-scaled clipped reversal "
            "IC 0.02088 both discarded on this viewed window",
            "survivorship-biased universe (0 delisted)",
            "vol scaling may degrade the reversal ranking",
        ),
        owner="paper-to-code-endpoint",
        budget=f"bounded: <={MAX_DISPATCHES} dispatches, $0 free model, retries 0",
        expires_at=datetime(2027, 6, 1, tzinfo=UTC),
        paper_card_ids=(),
    )
    hyp = registry.store(hypothesis, record_type="hypothesis")

    keep = bool(verdict and verdict.get("keep"))
    cand = (evaluation or {}).get("candidate") or {}
    pooled = cand.get("pooled") or {}
    mom_pooled = ((evaluation or {}).get("baseline_mom12_1") or {}).get("pooled") or {}
    source_for_hash = candidate_source or f"hermes_failed:{failure}"
    factor = registry.store(
        CandidateFactorArtifact(
            artifact_id=_uid("factor:candidate"),
            created_at=created_at,
            dsl_ast_hash=_sha256_text(source_for_hash),
            dsl_source=candidate_source or f"# hermes candidate unavailable: {failure}\n",
            lineage=(
                "citation:Jegadeesh1990_JournalOfFinancialEconomics_one-month-reversal",
                f"hypothesis:{hyp.artifact_id}",
                f"hermes_artifact_sha256:{candidate_sha}",
                f"spec_sha256:{_sha256_text(CANDIDATE_SPEC)}",
                "feature_contract:v2",
            ),
            feature_versions=("paper-to-code-reversal-v2",),
            lookbacks=(21, 20),
            universe="qlib105-dev2016-2022",
            hypothesis_card_id=hyp.artifact_id,
            status=ArtifactStatus.REJECTED,  # no promotion in this demo, either way
        ),
        record_type="factor",
    )
    registry.link(hyp.artifact_id, factor.artifact_id, "hypothesis_proposes_factor")
    metrics = {
        "outcome": "keep_by_gates_no_promotion" if keep else "discard",
        "candidate_mean_ic": str(pooled.get("mean_ic")),
        "candidate_comp_net_pct": str(pooled.get("comp_net_pct")),
        "candidate_icir": str(pooled.get("icir")),
        "candidate_fold_wins_vs_ew": str(cand.get("fold_wins_vs_ew")),
        "ew_pooled_net_pct": str((cand.get("pooled_ew_universe_buy_and_hold") or {}).get("comp_net_pct")),
        "mom12_1_mean_ic": str(mom_pooled.get("mean_ic")),
        "mom12_1_comp_net_pct": str(mom_pooled.get("comp_net_pct")),
        "mom12_1_fold_wins_vs_ew": str(((evaluation or {}).get("baseline_mom12_1") or {}).get("fold_wins_vs_ew")),
        "gate_legs": json.dumps((verdict or {}).get("legs") or {}),
        "gates_informative_only": json.dumps(gates, sort_keys=True),
        "spec_fidelity_match": str((fidelity or {}).get("match")),
        "hermes_artifact_sha256": str(candidate_sha),
        "failure": str(failure),
        "data_window": "dev folds 2016-2022 only; 2023+ truncated away",
        "trading_authority": "none",
        "promotion": "none",
    }
    experiment = registry.store(
        ExperimentArtifact(
            artifact_id=_uid("experiment:candidate"),
            created_at=created_at,
            candidate_id=factor.artifact_id,
            code_hash=_sha256_text(source_for_hash),
            data_snapshot_hash=_sha256_text(json.dumps((evaluation or {}).get("calendar_dev"), sort_keys=True)),
            environment_hash=_sha256_text(f"{sys.version}|{PRIMARY_MODEL}|paper-to-code-endpoint-v1"),
            windows=tuple(f"dev-{y}" for y in (cand.get("folds") or {}).keys()) or ("dev-2016-2022",),
            metrics=metrics,
            trial_count=1,
            status=ArtifactStatus.REJECTED,
        ),
        record_type="experiment",
    )
    registry.link(factor.artifact_id, experiment.artifact_id, "factor_tested_by_experiment")
    validation = registry.store(
        ValidationReport(
            artifact_id=_uid("validation:candidate"),
            created_at=created_at,
            experiment_id=experiment.artifact_id,
            leakage_check="candidate AST-validated pure function; executed only in "
            "no-network bwrap over PIT-sliced v2 payload (no row beyond idx)",
            temporal_validation="weekly signals 2016-2022, next-open execution; "
            "2023+ truncated before reads",
            multiple_testing="one preregistered candidate, one trial, no tuning",
            independent_replay=f"hermes artifact sha256={candidate_sha}; spec fidelity "
            f"match={(fidelity or {}).get('match')}",
            stability="deterministic closes/vol formula; gates evaluated once",
            portfolio_incrementality="compared vs EW buy-and-hold, SPY, and mom12_1 "
            "under identical #276 accounting",
            approved=False,  # NO promotion in this demo, regardless of gate outcome
            rationale=(
                "approved=false by demo design (no promotion); verdict "
                f"{'keep' if keep else 'discard'} per preregistered campaign gates "
                f"recorded in experiment metrics (failure={failure})"
            ),
        ),
        record_type="validation",
    )
    registry.link(experiment.artifact_id, validation.artifact_id, "experiment_validated_by")
    proof = {}
    for label, rec in (("hypothesis", hyp), ("factor", factor), ("experiment", experiment), ("validation", validation)):
        proof[label] = str(registry.get(rec.artifact_id).artifact_id) == str(rec.artifact_id)
    return {
        "approved": False,
        "ids": {
            "hypothesis": str(hyp.artifact_id),
            "factor": str(factor.artifact_id),
            "experiment": str(experiment.artifact_id),
            "validation": str(validation.artifact_id),
        },
        "retrieval_proof": proof,
        "registry_counts": {
            t: registry.count(t) for t in ("hypothesis", "factor", "experiment", "validation")
        },
        "hermes_artifact_sha256": hermes_sha,
    }


def run_demo(
    *,
    secrets_path: Path,
    hermes_venv: Path,
    hermes_clone: Path,
    provider_root: Path,
    manifest_path: Path,
    workdir: Path,
    registry_path: Path,
    evidence_out: Path | None,
) -> dict:
    started = time.monotonic()
    created_at = _now()
    gates = campaign_gates()
    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "started_at": created_at.isoformat(),
        "status": "preregistered",
        "bounds": {
            "max_dispatches_counted_at_dispatch": MAX_DISPATCHES,
            "max_legs": MAX_LEGS,
            "spacing_seconds_min": SPACING_SECONDS,
            "api_max_retries": 0,
            "max_output_tokens": 8192,
            "hermes_wall_seconds_per_leg": HERMES_WALL_SECONDS,
            "primary_model": PRIMARY_MODEL,
            "fallback_chain": list(FALLBACK_CHAIN),
            "endpoint": "127.0.0.1:4000 direct-streaming (buffered SSE, #326)",
            "spend_usd_verified_zero": None,
        },
        "preregistration": {
            "preregistered_at": created_at.isoformat(),
            "written_before_first_hermes_dispatch": True,
            "method_summary_own_words": METHOD_SUMMARY_OWN_WORDS,
            "citations_public_bibliographic_only": [
                "Jegadeesh, N. (1990). Evidence of predictable behavior of security returns. Journal of Financial Economics.",
            ],
            "repo_local_prior_measurements_same_viewed_window": {
                "pure_rev21_#276": "IC +0.0087, 2/7 folds vs EW (repo preregistration docs/plans/simple-baselines-preregistration-2026-12-11.md)",
                "campaign2_T0": "vol-scaled clipped 1-5d reversal with trend alignment, IC 0.02088, discarded (campaign-3 preregistration lineage)",
                "note": "this 21d vol-scaled definition is a distinct preregistered refinement; window is viewed and survivorship-biased; gates unchanged",
            },
            "expected_sign": EXPECTED_SIGN,
            "horizon": HORIZON,
            "candidate_spec": CANDIDATE_SPEC,
            "candidate_spec_sha256": _sha256_text(CANDIDATE_SPEC),
            "evaluation_gates_informative_only": gates,
            "verdict_rule": "keep iff ALL campaign gate legs pass, else discard; NO promotion either way (validation approved=false always)",
            "feature_contract": "v2 FeatureFrame score(frame, symbol, idx)",
        },
        "labels": {
            "model": "REAL (upstream Hermes via canonical local endpoint, direct streaming, free chain)",
            "candidate_code": "REAL Hermes artifact, AST-validated host-side, executed only in no-network bwrap",
            "data": "REAL dev folds 2016-2022 (2023+ CONSUMED, truncated away before reads)",
        },
        "cpu_only_env": {
            "CUDA_VISIBLE_DEVICES": os.environ.get("CUDA_VISIBLE_DEVICES"),
            "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS"),
            "MKL_NUM_THREADS": os.environ.get("MKL_NUM_THREADS"),
        },
    }
    # Preregistration is persisted BEFORE any endpoint dispatch.
    evidence_out_path = evidence_out
    if evidence_out_path is not None:
        evidence_out_path.parent.mkdir(parents=True, exist_ok=True)
        evidence_out_path.write_text(
            json.dumps(evidence, indent=2, sort_keys=True, default=float) + "\n", encoding="utf-8"
        )

    e2e = load_e2e()
    pcd = load_demonstrator()
    smoke = e2e._load_smoke_module()
    workdir.mkdir(parents=True, exist_ok=True)
    delegate_log: list[dict] = []
    pacing = e2e._PacingState(cap=MAX_DISPATCHES)
    secret_values: list[str] = []
    candidate_source: str | None = None
    candidate_sha: str | None = None
    evaluation: dict | None = None
    verdict: dict | None = None
    fidelity: dict | None = None
    failure: str | None = None
    attributions: list[dict] = []
    legs: list[dict] = []

    try:
        real_key, key_source = smoke._resolve_openrouter_key(secrets_path)
        secret_values.append(real_key)
        evidence["credential_source_name"] = key_source
        plaintexts = e2e.mint_tokens(ROOT / ".advisorai-coord" / "local-endpoint-e2e.tokens.json")
        secret_values.extend(plaintexts.values())
        if port_open(e2e.ENDPOINT_PORT):
            raise RuntimeError("transport:port_4000_already_in_use_before_start")

        for leg_no in range(1, MAX_LEGS + 1):
            leg_label = f"hermes-leg{leg_no}"
            work = workdir / f"leg{leg_no}"
            work.mkdir(parents=True, exist_ok=True)
            leg_record = run_endpoint_leg(
                e2e=e2e, smoke=smoke, plaintexts=plaintexts, real_key=real_key,
                hermes_venv=hermes_venv, hermes_clone=hermes_clone, work=work,
                pacing=pacing, delegate_log=delegate_log, leg_label=leg_label,
            )
            hermes_rec = leg_record.get("hermes") or {}
            cand = hermes_rec.pop("candidate_source", None)
            legs.append({**leg_record, "hermes_dispatches_sofar": dispatch_count(delegate_log)})
            if not costs_zero(delegate_log):
                failure = "nonzero_upstream_cost_observed"
                attributions.append(classify_failure("transport", failure, leg_record))
                break
            if cand:
                candidate_source = str(cand)
                candidate_sha = str(hermes_rec.get("artifact_sha256"))
                break
            detail = str(
                leg_record.get("failure") or hermes_rec.get("failure")
                or hermes_rec.get("validator") or "hermes_artifact_missing"
            )
            attributions.append({**classify_failure("hermes", detail, leg_record), "leg": leg_no})
            # Retry only with enough dispatch headroom for a clean 2-turn leg.
            if dispatch_count(delegate_log) + MIN_LEG2_DISPATCH_HEADROOM > MAX_DISPATCHES:
                failure = f"hermes_failed_no_headroom:{detail}"[:500]
                break
            failure = f"hermes_leg{leg_no}_failed:{detail}"[:500]

        evidence["legs"] = legs
        evidence["dispatches_counted_at_dispatch"] = dispatch_count(delegate_log)
        evidence["upstream_attempts_pacing"] = pacing.upstream_attempts
        evidence["spend_zero_verified"] = costs_zero(delegate_log)
        entries = []
        for e in delegate_log:
            entries.append({k: v for k, v in e.items() if k != "user_contents"})
        evidence["delegate_log"] = entries
        evidence["failure_attribution"] = attributions

        if candidate_source is None:
            raise RuntimeError(failure or "hermes_failed:artifact_missing")
        failure = None if leg_no == 1 or candidate_source else failure

        # Host-side AST validation only (candidate never executed on host).
        try:
            pcd.validate_candidate_source(candidate_source)
            from advisorai.research.autoresearch import require_valid_candidate

            require_valid_candidate(candidate_source)
        except Exception as exc:
            attributions.append(classify_failure("candidate", f"candidate_ast_invalid:{type(exc).__name__}: {exc}"))
            raise RuntimeError(f"candidate_ast_invalid:{type(exc).__name__}: {exc}") from exc
        evidence["candidate_ast_validation"] = "passed"

        # Build dev-only v2 frame (2023+ truncated before reads).
        from advisorai.research.autoresearch import BarsData, build_feature_frame

        bars = BarsData.from_provider(provider_root, window_end=gates["window_end"])
        frame = build_feature_frame(bars, window_end=gates["window_end"])
        frame_payload = frame.to_candidate_payload()
        sb = pcd._load_baselines()
        signals = sb.signal_dates_iso(list(frame.calendar), sb.TEST_YEARS)

        sandbox_record = pcd.run_sandbox_evaluation_v2(
            candidate_source=candidate_source,
            frame_payload=frame_payload,
            signals=signals,
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            work=workdir / "eval",
        )
        evidence["sandbox_evaluation"] = {
            k: v for k, v in (sandbox_record or {}).items() if k != "scores"
        }
        if not sandbox_record or sandbox_record.get("status") != "completed":
            attributions.append(
                classify_failure("sandbox", f"sandbox_eval_failed:{(sandbox_record or {}).get('failure')}")
            )
            raise RuntimeError(f"sandbox_eval_failed:{(sandbox_record or {}).get('failure')}")
        scores = sandbox_record["scores"]
        if not any(scores.values()):
            attributions.append(classify_failure("sandbox", "candidate_produced_no_finite_scores"))
            raise RuntimeError("candidate_produced_no_finite_scores")

        fidelity = spec_fidelity(scores, reference_scores(frame_payload, signals))
        evidence["spec_fidelity"] = fidelity
        if not fidelity["match"]:
            attributions.append(
                classify_failure("candidate", f"spec_deviation:mismatches={fidelity['mismatches']}:extra={fidelity['extra_candidate_scores']}")
            )
            raise RuntimeError("candidate_spec_deviation")

        evaluation = pcd.evaluate_candidate(
            scores_by_sym=scores, provider_root=provider_root, manifest_path=manifest_path
        )
        evidence["evaluation"] = evaluation
        cand_eval = evaluation["candidate"]
        verdict = gate_verdict(
            cand_eval["pooled"].get("mean_ic"),
            evaluation["baseline_mom12_1"]["pooled"].get("mean_ic"),
            cand_eval.get("fold_wins_vs_ew"),
            gates,
        )
        evidence["verdict"] = verdict
        evidence["outcome"] = "keep_no_promotion" if verdict["keep"] else "discard"
        if not verdict["keep"]:
            attributions.append(classify_failure("gate", f"gate_legs_failed:{[k for k, v in verdict['legs'].items() if not v]}"))
        evidence["failure_attribution"] = attributions
        evidence["status"] = "completed"
    except Exception as exc:
        failure = failure or f"{type(exc).__name__}: {exc}"[:500]
        if not attributions:
            attributions.append(classify_failure("hermes", failure))
        evidence["failure"] = failure
        evidence["failure_attribution"] = attributions
        evidence["status"] = "failed_workflow"
        if "dispatches_counted_at_dispatch" not in evidence:
            evidence["dispatches_counted_at_dispatch"] = dispatch_count(delegate_log)
            evidence["spend_zero_verified"] = costs_zero(delegate_log)
            evidence["delegate_log"] = [
                {k: v for k, v in e.items() if k != "user_contents"} for e in delegate_log
            ]
    finally:
        try:
            persistence = _persist_outcome(
                registry_path=registry_path,
                candidate_source=candidate_source,
                candidate_sha=candidate_sha,
                evaluation=evaluation,
                verdict=verdict,
                failure=failure,
                created_at=created_at,
                gates=gates,
                hermes_sha=candidate_sha,
                fidelity=fidelity,
            )
            evidence["persistence"] = persistence
        except Exception as exc:  # persistence failure is itself evidence
            evidence["persistence_failure"] = f"{type(exc).__name__}: {exc}"[:500]
        evidence["elapsed_seconds"] = round(time.monotonic() - started, 3)
        evidence["finished_at"] = _now().isoformat()
        evidence["port_4000_free_at_end"] = not port_open(4000)
        # Secret-absence scan over the serialized evidence (values only).
        blob = json.dumps(evidence, sort_keys=True, default=float)
        leaked = [s for s in secret_values if s and s in blob]
        evidence["secret_values_absent_from_evidence"] = not leaked
        if evidence_out_path is not None:
            evidence_out_path.parent.mkdir(parents=True, exist_ok=True)
            evidence_out_path.write_text(
                json.dumps(evidence, indent=2, sort_keys=True, default=float) + "\n", encoding="utf-8"
            )
    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets-path", type=Path, default=Path("/mnt/c/projects/advisorai-v3/secrets.env"))
    parser.add_argument("--hermes-venv", type=Path, default=Path("/home/maaro/omp-campaign3-data/hermes-smoke-venv"))
    parser.add_argument("--hermes-clone", type=Path, default=Path.home() / "advisorai-external" / "hermes-agent")
    parser.add_argument("--provider-root", type=Path, default=Path("/home/maaro/omp-campaign3-data/qlib-universe"))
    parser.add_argument("--manifest", type=Path, default=ROOT / "docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json")
    parser.add_argument("--workdir", type=Path, default=Path("/tmp/paper-to-code-work"))
    parser.add_argument("--registry-path", type=Path, default=Path("/tmp/paper-to-code-work/research.sqlite3"))
    parser.add_argument("--evidence-out", type=Path, default=ROOT / "docs/evidence/paper-to-code-endpoint-2026-12-29.json")
    args = parser.parse_args(argv)
    if os.environ.get("ADVISORAI_RUN_PAPER_TO_CODE") != "1":
        print("refused: set ADVISORAI_RUN_PAPER_TO_CODE=1 to run the paper-to-code endpoint demo")
        return 2
    for name, path in (
        ("hermes_venv", args.hermes_venv),
        ("hermes_clone", args.hermes_clone),
        ("provider_root", args.provider_root),
        ("manifest", args.manifest),
    ):
        if not path.is_dir() and name != "manifest":
            print(f"refused: {name} missing: {path}")
            return 2
        if name == "manifest" and not path.is_file():
            print(f"refused: {name} missing: {path}")
            return 2
    evidence = run_demo(
        secrets_path=args.secrets_path,
        hermes_venv=args.hermes_venv,
        hermes_clone=args.hermes_clone,
        provider_root=args.provider_root,
        manifest_path=args.manifest,
        workdir=args.workdir,
        registry_path=args.registry_path,
        evidence_out=args.evidence_out,
    )
    summary = {
        k: evidence.get(k)
        for k in ("status", "outcome", "failure", "elapsed_seconds", "dispatches_counted_at_dispatch")
    }
    if isinstance(evidence.get("persistence"), dict):
        summary["persistence"] = evidence["persistence"]
    print(json.dumps(summary, sort_keys=True, default=str))
    return 0 if evidence.get("persistence") else 1


if __name__ == "__main__":
    raise SystemExit(main())
