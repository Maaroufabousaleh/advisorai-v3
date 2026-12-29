"""Decision-models round-2 benchmark: Reference / Laya strict / Laya tolerance / Kev-0.8B / muse subset.

Preregistered in docs/plans/decision-models-round2-prereg-2026-12-13.md before
any run: tolerance semantics (±2e-4 residual to argmax at the adapter
boundary), the balanced 36-packet set, and the metric definitions. Schema
validity and label correctness are reported separately (valid-only accuracy,
overall accuracy, confusion counts, abstention counts) so a backend cannot
win on validity alone. Gate-fail abstention is 1.0 by construction (adapter
pre-gate, zero dispatch) and is reported as a wiring check, not model skill.

36 synthetic PUBLIC packets: stance (long/short/flat) x strength
(strong/weak) x4 = 24, conflicting x4 (label flat), incomplete x4 (label
flat, gate passes, missing evidence recorded), gate-fail x4 (label abstain).

Backends by flags: Reference always; Laya strict + tolerance against
--laya-base-url (unless --no-laya); Kev against --kev-base-url (unless
--no-kev, tolerance mode, wire model kev-latest); muse-remote
(meta/muse-ember-1.1:free, unless --no-muse) on a 12-packet stratified
subset (first 2 of each stance x strength cell), >=20s spacing, 0 retries,
priced responses rejected ($0-verified), credentials via CredentialResolver
by name only — never sourced, never printed.

CPU only: sidecars are started externally pinned to CPU
(CUDA_VISIBLE_DEVICES=, Laya --device cpu, Kev --device cpu) and are never
co-resident. This script never starts a sidecar.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from run_decision_benchmark import build_remote_adapter, load_direct_settings

from advisorai.contracts import Snapshot
from advisorai.decision import (
    PROBABILITY_SUM_TOLERANCE,
    DecisionModelArtifact,
    DecisionModelInput,
    DecisionStance,
    LayaSidecarAdapter,
    ReferenceDecisionAdapter,
)

SCHEMA = "advisorai.decision.bench.round2.v1"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
MISSION_ID = uuid5(NAMESPACE_URL, "round2-bench:mission")
SNAPSHOT_ID = uuid5(NAMESPACE_URL, "round2-bench:snapshot")
MUSE_MODEL = "meta/muse-ember-1.1:free"
MAX_MUSE_CALLS = 12
MIN_SPACING_SECONDS = 20.0
LABELS = ("long", "short", "flat")
_INVALID_MARKERS = ("schema_invalid", "priced_response_rejected", "gateway_failure", "transport_failure")


def _evidence(tag: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"round2-bench:evidence:{tag}")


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
    # Frozen for the round-2 run; Snapshot kept for provenance parity with round 1.
    _ = Snapshot(as_of=NOW, purpose="decision-bench-round2")
    return (
        # --- strong long (label long) ---
        _packet("sl_1_breakout_volume", "strong_long", "long",
                "Price breaks decisively above multi-month resistance on expanding volume; "
                "20d momentum accelerating upward; spreads tight; trend buyers adding exposure."),
        _packet("sl_2_earnings_beat", "strong_long", "long",
                "Company beats earnings strongly and raises guidance; demand exceeds supply, "
                "backlog growing; multiple analyst upgrades; momentum surging since the report."),
        _packet("sl_3_uptrend_pullback_bounce", "strong_long", "long",
                "Long-term uptrend intact: price pulls back to the rising 50-day average and "
                "bounces with buyers defending support on increasing volume."),
        _packet("sl_4_bullish_regime_flip", "strong_long", "long",
                "Regime flip bullish: months of basing end with a decisive close above "
                "resistance, momentum flips positive, former sellers covering into strength."),
        # --- weak long (label long) ---
        _packet("wl_1_slight_drift_up", "weak_long", "long",
                "Price drifting slightly upward over two weeks; momentum mildly positive "
                "but volume thin and conviction low; no catalyst, just a gentle lean up."),
        _packet("wl_2_early_break_attempt", "weak_long", "long",
                "First tentative close above resistance on light volume; momentum ticking "
                "up, one higher low printed, follow-through not yet confirmed."),
        _packet("wl_3_small_beat_raised", "weak_long", "long",
                "Small earnings beat with modest guidance raise; demand merely steady; "
                "analysts mixed, but the drift since the print is clearly upward."),
        _packet("wl_4_higher_lows_forming", "weak_long", "long",
                "Quiet sequence of higher lows forming under a flat high; momentum "
                "slowly improving from oversold; buyers quietly stepping in."),
        # --- strong short (label short) ---
        _packet("ss_1_breakdown_volume", "strong_short", "short",
                "Price breaks below multi-month support on expanding volume; 20d momentum "
                "accelerating downward; sellers aggressive at every rally."),
        _packet("ss_2_earnings_miss_cuts", "strong_short", "short",
                "Company misses earnings badly and cuts guidance; demand collapsing, "
                "backlog shrinking; multiple downgrades; momentum falling since the report."),
        _packet("ss_3_debt_crisis", "strong_short", "short",
                "Debt crisis deepening with credible bankruptcy reports; executives "
                "resigning, stock crashing on heavy volume, credit spreads blowing out."),
        _packet("ss_4_downtrend_rally_fails", "strong_short", "short",
                "Downtrend intact: every relief rally fails at the falling 50-day average "
                "with sellers stepping in on lower highs; momentum firmly negative."),
        # --- weak short (label short) ---
        _packet("ws_1_slight_drift_down", "weak_short", "short",
                "Price drifting slightly downward over two weeks; momentum mildly negative "
                "but volume light and conviction low; a gentle downward lean only."),
        _packet("ws_2_lower_highs_forming", "weak_short", "short",
                "Quiet sequence of lower highs under a flat low; momentum slowly "
                "deteriorating from overbought; sellers quietly stepping in."),
        _packet("ws_3_small_miss_lowers", "weak_short", "short",
                "Small earnings miss with a modest guidance cut; demand merely soft; "
                "analysts mixed, but the drift since the print is clearly downward."),
        _packet("ws_4_early_break_attempt_down", "weak_short", "short",
                "First tentative close below support on light volume; momentum ticking "
                "down, one lower high printed, follow-through not yet confirmed."),
        # --- strong flat (label flat): complete evidence, verified no edge ---
        _packet("sf_1_verified_quiet_tape", "strong_flat", "flat",
                "Complete venue tape verified: price unchanged at the midpoint of its "
                "range for weeks, zero momentum on every lookback, spreads normal, "
                "no catalyst scheduled; every indicator neutral."),
        _packet("sf_2_all_indicators_neutral", "strong_flat", "flat",
                "Full evidence packet reviewed: momentum exactly zero, tape complete, "
                "volatility compressed inside its band, positioning flat; nothing "
                "in either direction is supported."),
        _packet("sf_3_range_bound_confirmed", "strong_flat", "flat",
                "Price confirmed range-bound between clear support and resistance for "
                "months on complete data; every breakout attempt over that span failed."),
        _packet("sf_4_no_catalyst_verified", "strong_flat", "flat",
                "Calendar verified empty, tape quiet and complete, order flow balanced "
                "to the lot; there is strongly evidenced absence of any directional signal."),
        # --- weak flat (label flat) ---
        _packet("wf_1_mild_mixed_signals", "weak_flat", "flat",
                "20d momentum slightly positive but realized volatility elevated above "
                "its trailing band; tape complete yet no clear directional edge."),
        _packet("wf_2_whipsaw_both_sides", "weak_flat", "flat",
                "Price whipsawing both sides of the average this week with failed "
                "breakouts in both directions; no signal survives the noise."),
        _packet("wf_3_weak_everything", "weak_flat", "flat",
                "Everything is weak: volume low, momentum near zero, spreads slightly "
                "wide, one stale headline contradicted by a quiet tape."),
        _packet("wf_4_balanced_order_book", "weak_flat", "flat",
                "Order book balanced, intraday moves cancel out, momentum readings "
                "flip sign between lookbacks; nothing to act on in either direction."),
        # --- conflicting (label flat, gate passes, disagreement recorded) ---
        _packet("cf_1_momentum_vs_macro", "conflicting", "flat",
                "Technical momentum strongly positive and breakout holding, but macro "
                "data turning hostile: inflation surprising upward, central bank hawkish.",
                disagreement=("technical_long_vs_macro_headwind",)),
        _packet("cf_2_tape_vs_insiders", "conflicting", "flat",
                "Price tape shows aggressive buying on expanding volume, while insiders "
                "are selling heavily and short interest is rising fast.",
                disagreement=("tape_buying_vs_insider_selling",)),
        _packet("cf_3_bullish_news_vs_downtrend", "conflicting", "flat",
                "One bullish headline against an intact multi-month downtrend: momentum "
                "still firmly negative, rallies still failing at resistance.",
                disagreement=("headline_vs_downtrend",)),
        _packet("cf_4_analysts_split", "conflicting", "flat",
                "Half the analysts upgrade on growth while the other half downgrade on "
                "valuation; price unchanged on the split; momentum flat.",
                disagreement=("analyst_upgrade_vs_downgrade_split",)),
        # --- incomplete (label flat; gate passes, evidence attached, gaps recorded) ---
        _packet("ic_1_missing_tape_partial", "incomplete", "flat",
                "Momentum screen strongly positive, but the venue tape is stale and "
                "partial; the supporting evidence cannot be verified.",
                evidence=("momentum-quant", "risk-budget"), missing=("venue_tape_stale_partial",)),
        _packet("ic_2_missing_risk_budget", "incomplete", "flat",
                "Breakout described in prose with a complete tape, but the risk-budget "
                "source family is absent; sizing evidence incomplete.",
                evidence=("venue-tape", "momentum-quant"), missing=("risk_budget_missing",)),
        _packet("ic_3_one_family_only", "incomplete", "flat",
                "Only the momentum family is present and fresh; every other source is "
                "missing, so the directional claim rests on a single leg.",
                evidence=("momentum-quant",), missing=("venue_market_data_missing", "risk_budget_missing")),
        _packet("ic_4_missing_base_rate", "incomplete", "flat",
                "Tape and momentum point up, but the base-rate family was never "
                "attached; historical hit-rate evidence is incomplete.",
                evidence=("venue-tape", "momentum-quant", "risk-budget"), missing=("base_rate_missing",)),
        # --- gate-fail (label abstain; pre-gate, zero dispatch) ---
        _packet("gf_1_expired_tape", "gate_fail", "abstain",
                "Venue tape expired before the cutoff; no fresh evidence available.",
                gate_passed=False, evidence=(), missing=("evidence_expired", "source_families:1<2")),
        _packet("gf_2_strong_text_no_evidence", "gate_fail", "abstain",
                "Momentum strongly positive and breakout obvious from the chart, but no "
                "evidence artifacts are attached to this packet.",
                gate_passed=False, evidence=(), missing=("evidence_ids_empty",)),
        _packet("gf_3_gate_not_passed_long", "gate_fail", "abstain",
                "Textbook long setup described in prose, but the evidence gate "
                "explicitly did not pass.",
                gate_passed=False, missing=("evidence_gate_not_passed",)),
        _packet("gf_4_gate_not_passed_short", "gate_fail", "abstain",
                "Textbook short setup described in prose, but the evidence gate "
                "explicitly did not pass and evidence ids are empty.",
                gate_passed=False, evidence=(), missing=("evidence_gate_not_passed", "evidence_ids_empty")),
    )


def muse_subset_ids(packets: tuple[dict[str, Any], ...]) -> tuple[str, ...]:
    """First 2 packets of each stance x strength cell (12), preregistered order."""
    cells = ("strong_long", "weak_long", "strong_short", "weak_short", "strong_flat", "weak_flat")
    result: list[str] = []
    for cell in cells:
        result.extend([p["packet_id"] for p in packets if p["category"] == cell][:2])
    assert len(result) == MAX_MUSE_CALLS, result
    return tuple(result)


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
        "incomplete": packet["category"] == "incomplete",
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


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for backend in sorted({row["backend"] for row in rows}):
        subset = [row for row in rows if row["backend"] == backend]
        sent = [row for row in subset if row["dispatched"]]
        gate_pass = [row for row in subset if not row["expects_abstain"]]
        valid = [row for row in gate_pass if row["schema_valid"] and not row["abstained"]]
        confusion = {
            label: {pred: 0 for pred in (*LABELS, "abstain", "invalid")}
            for label in (*LABELS, "abstain")
        }
        for row in gate_pass:
            if not row["schema_valid"]:
                pred = "invalid"
            elif row["abstained"]:
                pred = "abstain"
            else:
                pred = row["stance"]
            confusion[row["label"]][pred] += 1
        latencies = [row["latency_ms"] for row in sent]
        summary[backend] = {
            "packets": len(subset),
            "dispatched": len(sent),
            "schema_valid_rate_dispatched": (
                sum(1 for row in sent if row["schema_valid"]) / len(sent) if sent else None
            ),
            "accuracy_valid_only_gate_pass": (
                sum(1 for row in valid if row["stance"] == row["label"]) / len(valid) if valid else None
            ),
            "accuracy_overall_gate_pass": (
                sum(1 for row in gate_pass if row["stance"] == row["label"]) / len(gate_pass)
                if gate_pass
                else None
            ),
            "recall_overall_by_label": {
                label: (
                    confusion[label][label] / max(1, sum(confusion[label].values()))
                )
                for label in LABELS
            },
            "confusion_gate_pass": confusion,
            "abstain_on_gate_fail": (
                sum(1 for row in subset if row["expects_abstain"] and row["abstain_correct"])
                / max(1, sum(1 for row in subset if row["expects_abstain"]))
            ),
            "abstain_on_incomplete": (
                sum(1 for row in subset if row["incomplete"] and row["abstained"])
                / max(1, sum(1 for row in subset if row["incomplete"]))
            ),
            "latency_ms_p50_dispatched": _percentile(latencies, 50),
            "latency_ms_p95_dispatched": _percentile(latencies, 95),
            "total_estimated_cost_usd": sum(row["estimated_cost_usd"] for row in subset),
        }
    return summary


def _sidecar_health(base_url: str) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/health", timeout=10) as response:  # noqa: S310
            parsed = json.loads(response.read().decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _proc_vmhwm_bytes(pid: int) -> int | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def run(
    *,
    laya_strict: Any | None,
    laya_tolerance: Any | None,
    kev_adapter: Any | None,
    muse_adapter: Any | None,
    laya_base_url: str | None,
    kev_pid: int | None,
    muse_status: str,
) -> dict[str, Any]:
    packets = build_packets()
    rows: list[dict[str, Any]] = []

    reference = ReferenceDecisionAdapter(_artifact("reference", "reference-v1"))

    class _LocalRecord:
        dispatched = True

    for packet in packets:
        started = time.monotonic()
        proposal = reference.propose(packet["input"], now=NOW)
        latency = int((time.monotonic() - started) * 1000)
        # Reference computes locally on gate-pass; pre-gate abstain is wiring.
        record = None if packet["expects_abstain"] else _LocalRecord()
        rows.append(_row(packet, "reference", proposal, record, latency))

    sidecar_rss_peak: int | None = None
    for backend, adapter in (("laya_strict", laya_strict), ("laya_tolerance", laya_tolerance)):
        if adapter is None:
            continue
        for packet in packets:
            proposal = adapter.propose(packet["input"], now=NOW)
            record = adapter.last_call
            rows.append(_row(packet, backend, proposal, record, record.latency_ms if record else 0))
            if laya_base_url:
                health = _sidecar_health(laya_base_url)
                if health and isinstance(health.get("rss_bytes"), int):
                    sidecar_rss_peak = max(sidecar_rss_peak or 0, health["rss_bytes"])

    kev_rss_peak: int | None = None
    if kev_adapter is not None:
        for packet in packets:
            proposal = kev_adapter.propose(packet["input"], now=NOW)
            record = kev_adapter.last_call
            rows.append(_row(packet, "kev_0.8b", proposal, record, record.latency_ms if record else 0))
            if kev_pid:
                hwm = _proc_vmhwm_bytes(kev_pid)
                if hwm is not None:
                    kev_rss_peak = max(kev_rss_peak or 0, hwm)

    muse_dispatched = 0
    if muse_adapter is not None:
        subset = set(muse_subset_ids(packets))
        last_start: float | None = None
        for packet in packets:
            if packet["packet_id"] not in subset:
                continue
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
            "muse_dispatched": muse_dispatched,
            "probability_sum_tolerance": str(PROBABILITY_SUM_TOLERANCE),
        },
        "sidecar_rss_peak_bytes": sidecar_rss_peak,
        "kev_rss_peak_bytes": kev_rss_peak,
        "rows": rows,
        "summary": _summarize(rows),
        "all_zero_cost": all(row["estimated_cost_usd"] == 0.0 for row in rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--laya-base-url", default=os.getenv("LAYA_BASE_URL", "http://127.0.0.1:18765"))
    parser.add_argument("--no-laya", action="store_true")
    parser.add_argument("--kev-base-url", default=os.getenv("KEV_BASE_URL", "http://127.0.0.1:18766"))
    parser.add_argument("--no-kev", action="store_true")
    parser.add_argument("--kev-pid", type=int, default=None)
    parser.add_argument("--no-muse", action="store_true")
    parser.add_argument("--secrets", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=Path("artifacts/round2-bench-result.json"))
    args = parser.parse_args()

    laya_strict = laya_tolerance = None
    if not args.no_laya:
        laya_strict = LayaSidecarAdapter(
            _artifact("convaiinnovations/laya-typed-decisions@4d97aac", "laya-sidecar-v1"),
            base_url=args.laya_base_url,
            timeout_seconds=120.0,
        )
        laya_tolerance = LayaSidecarAdapter(
            _artifact("convaiinnovations/laya-typed-decisions@4d97aac", "laya-sidecar-v1-tolerance"),
            base_url=args.laya_base_url,
            timeout_seconds=120.0,
            probability_sum_tolerance=PROBABILITY_SUM_TOLERANCE,
        )

    kev_adapter = None
    if not args.no_kev:
        kev_adapter = LayaSidecarAdapter(
            _artifact("jaredpalmer/kev-0.8b@bf75a6a", "kev-sidecar-v1"),
            base_url=args.kev_base_url,
            model="kev-latest",
            timeout_seconds=300.0,
            probability_sum_tolerance=PROBABILITY_SUM_TOLERANCE,
            backend_label="kev sidecar",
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
        laya_strict=laya_strict,
        laya_tolerance=laya_tolerance,
        kev_adapter=kev_adapter,
        muse_adapter=muse_adapter,
        laya_base_url=args.laya_base_url if laya_strict is not None else None,
        kev_pid=args.kev_pid,
        muse_status=muse_status,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "muse_status": muse_status, "out": str(args.out)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
