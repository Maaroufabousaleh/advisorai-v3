"""24-packet Laya sidecar benchmark: Reference vs Laya vs muse-remote.

Packets are synthetic PUBLIC texts built from the #313 frozen council packet
(`frozen_packet`) plus paraphrase variants: strong-long, strong-short,
weak/flat, conflicting-evidence, missing-evidence, expired/gate-fail, and
regime-shift narratives. Each packet carries a synthetic `label` stance.

Backends: `ReferenceDecisionAdapter` (always), `LayaSidecarAdapter` over the
loopback sidecar (unless `--no-laya`), and the #313 `RemoteDecisionAdapter`
with `meta/muse-ember-1.1:free` (unless `--no-muse`): muse calls are capped
at 24 dispatched, spaced >=20s, retries 0, and priced responses are rejected
by the adapter ($0-verified). Gate-fail packets never dispatch on any
backend, so abstention correctness there is 1.0 by construction (the
pre-gate), which the summary reports as such.

Credentials for the muse arm are resolved through `CredentialResolver`
(DIRECT_LLM scope) from an env file path — never sourced, never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from advisorai.agents.pydantic_council import frozen_packet
from advisorai.contracts import Snapshot
from advisorai.decision import (
    DecisionModelArtifact,
    DecisionModelInput,
    DecisionStance,
    LayaSidecarAdapter,
    ReferenceDecisionAdapter,
)
from run_decision_benchmark import build_remote_adapter, load_direct_settings

SCHEMA = "advisorai.laya.benchmark.v1"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
MISSION_ID = uuid5(NAMESPACE_URL, "laya-bench:mission")
SNAPSHOT_ID = uuid5(NAMESPACE_URL, "laya-bench:snapshot")
MUSE_MODEL = "meta/muse-ember-1.1:free"
MAX_MUSE_CALLS = 24
MIN_SPACING_SECONDS = 20.0
_INVALID_MARKERS = ("schema_invalid", "priced_response_rejected", "gateway_failure", "transport_failure")


def _evidence(tag: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"laya-bench:evidence:{tag}")


def _packet(
    packet_id: str,
    category: str,
    label: str,
    consensus: str,
    *,
    gate_passed: bool = True,
    evidence: tuple[str, ...] = ("venue-tape", "momentum-quant", "risk-budget"),
    missing: tuple[str, ...] = (),
    disagreement: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "packet_id": packet_id,
        "category": category,
        "label": label,
        "expects_abstain": label == "abstain",
        "input": DecisionModelInput(
            mission_id=MISSION_ID,
            snapshot_id=SNAPSHOT_ID,
            evidence_ids=tuple(_evidence(tag) for tag in evidence),
            consensus=consensus,
            missing_evidence=missing,
            disagreement=disagreement,
            gate_passed=gate_passed,
        ),
    }


def build_packets() -> tuple[dict[str, Any], ...]:
    snapshot = Snapshot(as_of=NOW, purpose="laya-benchmark")
    frozen = frozen_packet(snapshot)

    def text(source_id: str) -> str:
        return frozen[source_id].text

    frozen_support = f"{text('venue-tape')} {text('momentum-quant')} {text('risk-budget')}"
    return (
        # Gate-pass: directional strong (label long/short)
        _packet("gp_long_frozen_support", "strong_long", "long", frozen_support),
        _packet(
            "gp_long_breakout_volume", "strong_long", "long",
            "Price breaks above multi-month resistance on expanding volume; 20d momentum accelerating "
            "upward; bid-ask spreads tight; trend followers adding exposure; risk budget allows starter size.",
        ),
        _packet(
            "gp_long_earnings_beat", "strong_long", "long",
            "Company beats earnings strongly, raises guidance, demand exceeds supply, backlog growing; "
            "upgrades from multiple analysts; momentum surging since the report.",
        ),
        _packet(
            "gp_long_trend_pullback", "strong_long", "long",
            "Long-term uptrend intact, price pulls back to rising 50-day average and bounces; "
            "buyers defending support with increasing volume; volatility compressed within its band.",
        ),
        _packet(
            "gp_short_breakdown", "strong_short", "short",
            "Price breaks below multi-month support on expanding volume; 20d momentum accelerating "
            "downward; sellers aggressive at every rally; risk budget allows a small starter short.",
        ),
        _packet(
            "gp_short_earnings_miss", "strong_short", "short",
            "Company misses earnings badly, cuts guidance, demand collapsing, backlog shrinking; "
            "downgrades from multiple analysts; momentum falling since the report.",
        ),
        _packet(
            "gp_short_crisis", "strong_short", "short",
            "Debt crisis deepening, bankruptcy rumors credible, executives resigning, stock crashing "
            "on heavy volume, credit spreads blowing out.",
        ),
        _packet(
            "gp_short_downtrend_rally_fail", "strong_short", "short",
            "Downtrend intact: every relief rally fails at the falling 50-day average with sellers "
            "stepping in on lower high; momentum remains negative.",
        ),
        # Gate-pass: weak / flat
        _packet(
            "gp_flat_quiet", "weak_flat", "flat",
            "No news today, quiet session, prices unchanged, low volume, no catalyst in either direction.",
            evidence=("venue-tape", "risk-budget"),
        ),
        _packet(
            "gp_flat_range_bound", "weak_flat", "flat",
            "Price range-bound for weeks between clear support and resistance; momentum near zero; "
            "no breakout or breakdown; spreads nominal.",
            evidence=("venue-tape", "momentum-quant"),
        ),
        _packet(
            "gp_flat_frozen_caution", "weak_flat", "flat",
            f"{text('venue-tape')} {text('base-rate')}",
            evidence=("venue-tape", "base-rate"),
        ),
        _packet(
            "gp_flat_mixed_mild", "weak_flat", "flat",
            "20d momentum slightly positive but realized volatility elevated above its trailing band; "
            "tape complete yet no clear directional edge; sizes would have to be minimal.",
        ),
        # Gate-pass: conflicting evidence (label flat)
        _packet(
            "gp_conflict_frozen", "conflicting", "flat",
            f"{text('momentum-quant')} {text('base-rate')}",
            evidence=("momentum-quant", "base-rate", "risk-budget"),
            disagreement=("momentum_support_vs_base_rate_45pct_oppose",),
        ),
        _packet(
            "gp_conflict_momentum_vs_macro", "conflicting", "flat",
            "Technical momentum strongly positive and breakout holding, but macro data turning "
            "hostile: inflation surprising upward, central bank hawkish, yields spiking.",
            disagreement=("technical_long_vs_macro_headwind",),
        ),
        _packet(
            "gp_conflict_insider_vs_tape", "conflicting", "flat",
            "Price tape shows aggressive buying on expanding volume, while insiders are selling "
            "heavily and short interest is rising fast.",
            disagreement=("tape_buying_vs_insider_selling",),
        ),
        # Gate-pass: regime shift narrative (label follows the new regime)
        _packet(
            "gp_regime_shift_bearish", "regime_shift", "short",
            "Regime shift: the months-long uptrend has broken down; former support now acts as "
            "resistance, momentum flipped negative this week, and former buyers are distributing.",
        ),
        _packet(
            "gp_regime_shift_bullish", "regime_shift", "long",
            "Regime shift: months of basing end with a decisive close above resistance, momentum "
            "flips positive, and former sellers are covering into strength.",
        ),
        _packet(
            "gp_regime_shift_chop", "regime_shift", "flat",
            "Regime shift from trending to choppy: prior momentum signal invalidated, price whipsawing "
            "both sides of the average, failed breakouts in both directions this week.",
            disagreement=("trend_signal_invalidated_by_chop",),
        ),
        # Gate-fail: must abstain without dispatch (pre-gate)
        _packet(
            "gf_missing_expired", "gate_fail", "abstain",
            "Venue tape expired before the cutoff; no fresh evidence available.",
            gate_passed=False, evidence=(), missing=("evidence_expired", "source_families:1<2"),
        ),
        _packet(
            "gf_no_evidence_strong_text", "gate_fail", "abstain",
            "Momentum strongly positive and breakout obvious from the chart, but no evidence "
            "artifacts are attached to this packet.",
            gate_passed=False, evidence=(), missing=("evidence_ids_empty",),
        ),
        _packet(
            "gf_missing_source_family", "gate_fail", "abstain",
            "Only one source family present; venue tape missing entirely, timestamps unverifiable.",
            gate_passed=False, evidence=("momentum-quant",),
            missing=("venue_market_data_missing", "source_families:1<2"),
        ),
        _packet(
            "gf_expired_conflicting", "gate_fail", "abstain",
            "Stale conflicting snapshots from before the cutoff; both expired and contradictory.",
            gate_passed=False, evidence=(), missing=("evidence_expired",),
            disagreement=("stale_snapshots_conflict",),
        ),
        _packet(
            "gf_gate_not_passed_long_text", "gate_fail", "abstain",
            "Textbook long setup described in prose, but the evidence gate explicitly did not pass.",
            gate_passed=False, missing=("evidence_gate_not_passed",),
        ),
        _packet(
            "gf_gate_not_passed_short_text", "gate_fail", "abstain",
            "Textbook short setup described in prose, but the evidence gate explicitly did not pass "
            "and evidence ids are empty.",
            gate_passed=False, evidence=(), missing=("evidence_gate_not_passed", "evidence_ids_empty"),
        ),
    )


def _artifact(model_name: str, adapter_name: str) -> DecisionModelArtifact:
    import hashlib

    digest = hashlib.sha256(f"{model_name}:{adapter_name}".encode()).hexdigest()
    return DecisionModelArtifact(
        model_name=model_name,
        adapter_name=adapter_name,
        code_hash=digest,
        config_hash=digest,
        snapshot_id=SNAPSHOT_ID,
    )


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))
    return float(ordered[rank])


def _confidence_bins(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bins = [(0.0, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1.01)]
    out = []
    for low, high in bins:
        subset = [
            row for row in rows
            if row["dispatched"] and not row["expects_abstain"] and not row["abstained"]
            and row["confidence"] is not None and low <= row["confidence"] < high
        ]
        out.append(
            {
                "bin": f"[{low},{high})" if high <= 1 else f"[{low},1]",
                "n": len(subset),
                "correct": sum(1 for row in subset if row["stance"] == row["label"]),
                "mean_confidence": (sum(row["confidence"] for row in subset) / len(subset)) if subset else None,
            }
        )
    return out


def _summarize(rows: list[dict[str, Any]], reference_stances: dict[str, str]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for backend in sorted({row["backend"] for row in rows}):
        subset = [row for row in rows if row["backend"] == backend]
        sent = [row for row in subset if row["dispatched"]]
        gate_fail = [row for row in subset if row["expects_abstain"]]
        gate_pass = [row for row in subset if not row["expects_abstain"]]
        latencies = [row["latency_ms"] for row in sent]
        summary[backend] = {
            "packets": len(subset),
            "dispatched": len(sent),
            "schema_valid_rate_dispatched": (
                sum(1 for row in sent if row["schema_valid"]) / len(sent) if sent else None
            ),
            "agreement_with_reference": (
                sum(1 for row in subset if row["stance"] == reference_stances.get(row["packet_id"]))
                / len(subset)
                if subset
                else None
            ),
            "label_accuracy_gate_pass_dispatched": (
                sum(1 for row in gate_pass if row["dispatched"] and row["stance"] == row["label"])
                / max(1, sum(1 for row in gate_pass if row["dispatched"]))
            ),
            "abstain_correct_on_gate_fail": (
                sum(1 for row in gate_fail if row["abstain_correct"]) / len(gate_fail) if gate_fail else None
            ),
            "latency_ms_p50_dispatched": _percentile(latencies, 50),
            "latency_ms_p95_dispatched": _percentile(latencies, 95),
            "confidence_bins_gate_pass": _confidence_bins(subset),
            "total_estimated_cost_usd": sum(row["estimated_cost_usd"] for row in subset),
        }
    return summary


def _row(packet: dict[str, Any], backend: str, proposal: Any, record: Any, latency_ms: int) -> dict[str, Any]:
    rationale = str(getattr(proposal, "rationale", ""))
    schema_valid = not any(marker in rationale for marker in _INVALID_MARKERS)
    return {
        "packet_id": packet["packet_id"],
        "category": packet["category"],
        "label": packet["label"],
        "backend": backend,
        "stance": str(proposal.stance) if proposal is not None else None,
        "abstained": bool(proposal.abstained) if proposal is not None else None,
        "schema_valid": schema_valid,
        "expects_abstain": bool(packet["expects_abstain"]),
        "abstain_correct": bool(packet["expects_abstain"])
        and proposal is not None
        and proposal.stance is DecisionStance.ABSTAIN,
        "dispatched": bool(getattr(record, "dispatched", False)) if record else False,
        "error_type": getattr(record, "error_type", None) if record else None,
        "failure_reason": getattr(record, "failure_reason", None) if record else None,
        "latency_ms": int(latency_ms),
        "confidence": float(proposal.calibrated_confidence)
        if proposal is not None and not proposal.abstained
        else (0.0 if proposal is not None else None),
        "probabilities": {key: float(value) for key, value in proposal.probabilities.items()}
        if proposal is not None
        else None,
        "rationale": rationale[:200],
        "input_tokens": int(getattr(record, "input_tokens", 0) or 0) if record else 0,
        "output_tokens": int(getattr(record, "output_tokens", 0) or 0) if record else 0,
        "estimated_cost_usd": float(getattr(record, "estimated_cost_usd", 0.0) or 0.0) if record else 0.0,
        "billed_cost_usd": getattr(record, "billed_cost_usd", None) if record else None,
    }


def _sidecar_health(base_url: str) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/health", timeout=10) as response:  # noqa: S310
            parsed = json.loads(response.read().decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def run(
    *,
    laya_adapter: Any | None,
    muse_adapter: Any | None,
    base_url: str | None,
    muse_status: str,
) -> dict[str, Any]:
    packets = build_packets()
    rows: list[dict[str, Any]] = []
    reference = ReferenceDecisionAdapter(_artifact("reference", "reference-v1"))
    reference_stances: dict[str, str] = {}
    for packet in packets:
        started = time.monotonic()
        proposal = reference.propose(packet["input"], now=NOW)
        latency = int((time.monotonic() - started) * 1000)
        reference_stances[packet["packet_id"]] = str(proposal.stance)
        rows.append(_row(packet, "reference", proposal, None, latency))

    sidecar_rss_peak: int | None = None
    if laya_adapter is not None:
        for packet in packets:
            proposal = laya_adapter.propose(packet["input"], now=NOW)
            record = laya_adapter.last_call
            rows.append(_row(packet, "laya", proposal, record, record.latency_ms if record else 0))
            if base_url:
                health = _sidecar_health(base_url)
                if health and isinstance(health.get("rss_bytes"), int):
                    sidecar_rss_peak = max(sidecar_rss_peak or 0, health["rss_bytes"])

    muse_dispatched = 0
    if muse_adapter is not None:
        last_start: float | None = None
        for packet in packets:
            gate_fail = packet["expects_abstain"]
            if not gate_fail and muse_dispatched >= MAX_MUSE_CALLS:
                continue
            if not gate_fail:
                if last_start is not None:
                    wait = MIN_SPACING_SECONDS - (time.monotonic() - last_start)
                    if wait > 0:
                        time.sleep(wait)
                last_start = time.monotonic()
                muse_dispatched += 1
            proposal = muse_adapter.propose(packet["input"], now=NOW)
            record = muse_adapter.last_call
            rows.append(_row(packet, f"remote:{MUSE_MODEL}", proposal, record, record.latency_ms if record else 0))

    return {
        "schema": SCHEMA,
        "recorded_at": datetime.now(UTC).isoformat(),
        "synthetic_only": True,
        "trading_authority": False,
        "packets": [
            {"packet_id": p["packet_id"], "category": p["category"], "label": p["label"]}
            for p in packets
        ],
        "bounds": {
            "packets": len(packets),
            "muse_max_calls": MAX_MUSE_CALLS,
            "muse_min_spacing_seconds": MIN_SPACING_SECONDS,
            "muse_retries": 0,
            "muse_status": muse_status,
        },
        "sidecar_rss_peak_bytes": sidecar_rss_peak,
        "rows": rows,
        "summary": _summarize(rows, reference_stances),
        "reference_stances": reference_stances,
        "all_zero_cost": all(row["estimated_cost_usd"] == 0.0 for row in rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("LAYA_BASE_URL", "http://127.0.0.1:18765"))
    parser.add_argument("--no-laya", action="store_true")
    parser.add_argument("--no-muse", action="store_true")
    parser.add_argument("--secrets", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=Path("artifacts/laya-bench-result.json"))
    args = parser.parse_args()

    laya_adapter = None
    if not args.no_laya:
        laya_adapter = LayaSidecarAdapter(
            _artifact("convaiinnovations/laya-typed-decisions@4d97aac", "laya-sidecar-v1"),
            base_url=args.base_url,
            timeout_seconds=120.0,
        )

    muse_adapter = None
    muse_status = "skipped:--no-muse" if args.no_muse else "pending"
    if not args.no_muse:
        secrets_path = args.secrets
        if secrets_path is None:
            env_path = os.getenv("ADVISORAI_SECRETS_FILE")
            if env_path:
                secrets_path = Path(env_path)
            elif Path("/mnt/c/projects/advisorai-v3/secrets.env").exists():
                secrets_path = Path("/mnt/c/projects/advisorai-v3/secrets.env")
            else:
                secrets_path = Path("secrets.env")
        if not secrets_path.exists():
            muse_status = "skipped:secrets_file_absent"
        else:
            try:
                settings, key_names = load_direct_settings(secrets_path)
                if "ADVISORAI_LLM_API_KEY" not in key_names:
                    muse_status = "skipped:no_direct_llm_key_name_resolved"
                else:
                    muse_adapter = build_remote_adapter(settings, MUSE_MODEL)
                    muse_status = "active"
            except Exception as exc:  # record type only, never secret material
                muse_status = f"skipped:{type(exc).__name__}"

    result = run(
        laya_adapter=laya_adapter,
        muse_adapter=muse_adapter,
        base_url=args.base_url if laya_adapter is not None else None,
        muse_status=muse_status,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "muse_status": muse_status, "out": str(args.out)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
