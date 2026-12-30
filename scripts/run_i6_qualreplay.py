#!/usr/bin/env python3
"""I6-QUALREPLAY: rescore bounded-cycle candidates on the qualified panel.

Preregistered spec (fixed before the run; see
``docs/evidence/i6-qualreplay-2026-12-30.md``): verify the I5-BARS frozen
snapshot hash, seal scoring to bars <= 2022-12-31, rescore the exact
bounded-cycle DSL pair (``test_i6_research_brain.py``) with its exact
hit-rate rule and gate per symbol (SPY/TLT; AAPL gap G1 named, never
fabricated), then run the preregistered ``research.replay`` momentum
exposure on the same sealed snapshot. Both outcomes are persisted to
the existing ResearchRegistry and asserted retrievable. Offline, CPU
only, no network, no orders, no promotion, no new store.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.phase4.signal_policy import (  # noqa: E402
    SignalPolicyFamily,
    SignalPolicySpec,
)
from advisorai.research import (  # noqa: E402
    ArtifactStatus,
    CandidateFactorArtifact,
    ExperimentArtifact,
    ResearchRegistry,
    ValidationReport,
)
from advisorai.research import factors as dsl  # noqa: E402
from advisorai.research.replay import ExposureSpec, load_snapshot_bars, run_replay  # noqa: E402

EXPECTED_BARS_SHA256 = "86183246194fb71274114b5ef98fe713963ffd98825ceb0592ac06a3af1231e3"
SEAL_END = "2022-12-31"
NS = "i6-qualreplay-v1"
FIXED_TIME = datetime(2026, 12, 30, tzinfo=UTC)
SYMBOLS = ("SPY", "TLT")  # AAPL: gap G1, no bars on disk (I5-BARS)

# Exact bounded-cycle candidate sources (test_i6_research_brain.py).
MEANREV_DSL = (
    '{"op": "neg", "args": [{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}]}'
)
MOMENTUM_DSL = '{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}'


def _uid(kind: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"{NS}:{kind}"))


def _streaming_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hit_rate(source: str, series: dict) -> tuple[str, int, int]:
    """Exact bounded-cycle rule: sign vs next-bar (close - open), zeros skipped."""
    values = dsl.evaluate(dsl.parse(source), series).values
    correct = total = 0
    for i in range(len(values) - 1):
        nxt = series["close"][i + 1] - series["open"][i + 1]
        if values[i] == 0 or nxt == 0:
            continue
        total += 1
        correct += int((values[i] > 0) == (nxt > 0))
    return (f"{correct / total:.4f}" if total else "0.0000"), correct, total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot",
        default="~/private-advisorai-data/etf-daily-2015-2025-v1",
        help="Frozen qualified snapshot directory (I5-BARS panel).",
    )
    parser.add_argument(
        "--state-dir",
        default="var/i6-qualreplay",
        help="Isolated state root (registry + sealed snapshot + result).",
    )
    args = parser.parse_args()

    snapshot_root = Path(args.snapshot).expanduser().resolve()
    state_dir = Path(args.state_dir)
    if not state_dir.is_absolute():
        state_dir = (REPOSITORY_ROOT / state_dir).resolve()
    if (
        state_dir == (REPOSITORY_ROOT / "var" / "advisorai").resolve()
        or (REPOSITORY_ROOT / "var" / "advisorai").resolve() in state_dir.parents
    ):
        raise ValueError("state must stay outside var/advisorai")

    bars_path = snapshot_root / "bars.json"
    full_sha = _streaming_sha256(bars_path)
    if full_sha != EXPECTED_BARS_SHA256:
        raise ValueError(f"bars sha256 mismatch: {full_sha} != {EXPECTED_BARS_SHA256}")
    raw = json.loads(bars_path.read_text())
    sealed = {symbol: [row for row in raw[symbol] if row["date"] <= SEAL_END] for symbol in SYMBOLS}
    sealed_root = state_dir / "sealed-snapshot"
    sealed_root.mkdir(parents=True, exist_ok=True)
    sealed_payload = json.dumps(sealed, sort_keys=True).encode()
    (sealed_root / "bars.json").write_bytes(sealed_payload)
    sealed_sha = hashlib.sha256(sealed_payload).hexdigest()
    bars, sealed_snapshot_hash = load_snapshot_bars(sealed_root)
    assert sealed_snapshot_hash == sealed_sha

    registry = ResearchRegistry(state_dir / "research.sqlite3")
    code_hash = hashlib.sha256(Path(dsl.__file__ or "").read_bytes()).hexdigest()
    env_hash = hashlib.sha256(b"i6-qualreplay-env-v1").hexdigest()

    pair_results = []
    for symbol in SYMBOLS:
        series = {
            "close": tuple(bar["adj_close"] for bar in bars[symbol]),
            "open": tuple(bar["open"] for bar in bars[symbol]),
        }
        baseline_rate, _, _ = _hit_rate(MOMENTUM_DSL, series)
        for label, source in (("meanrev", MEANREV_DSL), ("momentum", MOMENTUM_DSL)):
            expr = dsl.parse(source)
            factor_id = uuid5(NAMESPACE_URL, f"{NS}:factor:{symbol}:{label}")
            registry.store(
                CandidateFactorArtifact(
                    artifact_id=factor_id,
                    created_at=FIXED_TIME,
                    dsl_ast_hash=dsl.canonical_hash(expr),
                    dsl_source=source,
                    lineage=("i6-bounded-cycle-candidate", f"i5-bars-panel:{symbol}"),
                    feature_versions=("adj_close-as-close-v1", "open-v1"),
                    lookbacks=(1,),
                    universe=symbol,
                    status=ArtifactStatus.PROPOSED,
                ),
                record_type="factor",
            )
            rate, correct, total = _hit_rate(source, series)
            approved = float(rate) > float(baseline_rate) and float(rate) >= 0.6
            exp_id = uuid5(NAMESPACE_URL, f"{NS}:experiment:{symbol}:{label}")
            registry.store(
                ExperimentArtifact(
                    artifact_id=exp_id,
                    created_at=FIXED_TIME,
                    candidate_id=factor_id,
                    code_hash=code_hash,
                    data_snapshot_hash=sealed_snapshot_hash,
                    environment_hash=env_hash,
                    windows=(f"sealed<={SEAL_END}",),
                    metrics={
                        "candidate_hit_rate": rate,
                        "baseline_hit_rate": baseline_rate,
                        "correct": str(correct),
                        "predictions": str(total),
                        "bars": str(len(series["close"])),
                        "snapshot_source": "etf-daily-2015-2025-v1-sealed-2022-12-31",
                        "full_snapshot_sha256": full_sha,
                        "close_mapping": "adj_close (snapshot stores no close field)",
                        "aapl_gap": "G1: no AAPL bars on disk; leg omitted, not fabricated",
                        "trading_authority": "none",
                    },
                    trial_count=1,
                    status=ArtifactStatus.VALIDATED if approved else ArtifactStatus.REJECTED,
                ),
                record_type="experiment",
            )
            registry.link(factor_id, exp_id, "factor_tested_by_experiment")
            val_id = uuid5(NAMESPACE_URL, f"{NS}:validation:{symbol}:{label}")
            registry.store(
                ValidationReport(
                    artifact_id=val_id,
                    created_at=FIXED_TIME,
                    experiment_id=exp_id,
                    leakage_check="DSL evaluator is past-only by construction",
                    temporal_validation="sign scored vs next bar only; bars sealed <=2022-12-31",
                    multiple_testing="two preregistered candidates per symbol, both retained",
                    independent_replay=f"factors.evaluate recomputed hit_rate={rate} vs baseline {baseline_rate}",
                    stability="deterministic on hash-pinned sealed panel",
                    portfolio_incrementality="not assessed; no trading authority",
                    approved=approved,
                    rationale=(
                        "approved: beats momentum baseline and >=0.6"
                        if approved
                        else "rejected: does not beat baseline or below 0.6"
                    ),
                ),
                record_type="validation",
            )
            registry.link(exp_id, val_id, "experiment_validated_by")
            pair_results.append(
                {
                    "symbol": symbol,
                    "candidate": label,
                    "hit_rate": rate,
                    "baseline_hit_rate": baseline_rate,
                    "correct": correct,
                    "predictions": total,
                    "bars": len(series["close"]),
                    "approved": approved,
                    "factor_id": str(factor_id),
                    "experiment_id": str(exp_id),
                    "validation_id": str(val_id),
                }
            )

    # Registry assert: both candidates' outcomes retrievable (fresh read).
    fresh = ResearchRegistry(state_dir / "research.sqlite3")
    for item in pair_results:
        exp = fresh.get(
            uuid5(NAMESPACE_URL, f"{NS}:experiment:{item['symbol']}:{item['candidate']}")
        )
        assert exp is not None, f"experiment not retrievable: {item}"
        assert exp.status.value == ("validated" if item["approved"] else "rejected")

    spec = SignalPolicySpec(policy_id="tsmom-sign-only-v1", family=SignalPolicyFamily.SIGN_ONLY)
    replay = run_replay(
        registry=registry,
        snapshot_root=sealed_root,
        exposures=tuple(ExposureSpec(symbol=s) for s in SYMBOLS),
        spec=spec,
        environment_hash=env_hash,
        require_all_windows=False,
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    result = {
        "item": "I6-QUALREPLAY",
        "repository_commit": head,
        "seal_end": SEAL_END,
        "full_snapshot_sha256": full_sha,
        "sealed_snapshot_sha256": sealed_sha,
        "sealed_bars_per_symbol": {s: len(bars[s]) for s in SYMBOLS},
        "gaps": ["G1 AAPL bars absent (leg omitted)", "G2-G7 inherited from I5-BARS manifest"],
        "bounded_cycle_pair": pair_results,
        "replay": {
            "factor_hash": replay.factor_hash,
            "snapshot_hash": replay.snapshot_hash,
            "policy_id": replay.policy_id,
            "failed": list(replay.failed),
            "exposures": [
                {
                    "symbol": e.symbol,
                    "observations": e.observations,
                    "trade_count": e.trade_count,
                    "net_bps": f"{e.net_bps:.2f}",
                    "baseline_net_bps": f"{e.baseline_net_bps:.2f}",
                    "directional_accuracy": (
                        f"{e.directional_accuracy:.4f}"
                        if e.directional_accuracy is not None
                        else "n/a"
                    ),
                    "experiment_id": str(e.experiment_id),
                    "windows": [
                        {
                            "window": w.name,
                            "observations": w.observations,
                            "trades": w.trade_count,
                            "net_bps": f"{w.net_bps:.2f}",
                            "baseline_net_bps": f"{w.baseline_net_bps:.2f}",
                        }
                        for w in e.windows
                    ],
                }
                for e in replay.exposures
            ],
        },
        "registry_counts": {t: registry.count(t) for t in ("factor", "experiment", "validation")},
    }
    out = state_dir / "result.json"
    out.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
