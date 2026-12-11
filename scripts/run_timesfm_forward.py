#!/usr/bin/env python3
"""Run one real TimesFM3 forward pass on the frozen synthetic SPY window.

Identical protocol to the PR #240 challengers (Chronos-2-small, TTM-R2,
Kronos-small): synthetic daily SPY bars, cutoff index 2847, 512-bar past-only
context, 21-step horizon, realized closes scoring-only. Compares MAE (bps)
against the naive baseline recomputed in-window and the recorded #240
numbers (naive 107.83, Chronos-2-small 107.43, TTM-R2 153.16,
Kronos-small 178.38 bps).

Usage:
    PYTHONPATH=src .venv/bin/python scripts/run_timesfm_forward.py \
        [--snapshot <dir>] [--out <dir>] [--device cpu]

If --snapshot does not exist it is materialized from the synthetic fixture
generator (``synthetic-daily-2015-2025-v1``). Weights load from the shared
HF cache by local path only -- this script never downloads. Missing
checkpoint/package quarantines with exit 2 (no fallback model). Research
evidence only: TimesFM3 weights are non-commercial licensed; no promotion.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from advisorai.models.forecasting import ModelUnavailable
from advisorai.research.modelfabric import run_timesfm3_evidence
from advisorai.research.synthetic import materialize as materialize_synthetic

# Recorded on this identical window by PR #240 (synthetic, n=1 window).
RECORDED_MAE_BPS = {
    "naive": 107.83,
    "chronos-2-small": 107.43,
    "ttm-r2": 153.16,
    "kronos-small": 178.38,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=Path("data/research-replay/snapshots/synthetic-daily-2015-2025-v1"),
        help="frozen snapshot dir (materialized from the synthetic generator if absent)",
    )
    parser.add_argument("--symbol", default="SPY")
    parser.add_argument("--out", type=Path, default=None, help="evidence output directory")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--hf-cache-root", type=Path, default=None)
    args = parser.parse_args()

    snapshot_root = args.snapshot
    if not snapshot_root.exists():
        materialize_synthetic(snapshot_root)

    try:
        evidence = run_timesfm3_evidence(
            snapshot_root=snapshot_root,
            symbol=args.symbol,
            hf_cache_root=args.hf_cache_root,
            device=args.device,
        )
    except ModelUnavailable as exc:
        print(f"TIMESFM3 UNAVAILABLE (quarantined, no fallback): {exc}", file=sys.stderr)
        return 2

    out = args.out or Path("artifacts/native-delivery/I4/timesfm-forward")
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "manifest.json"
    manifest.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(f"candidate: {evidence['candidate']} @ {evidence['revision']}")
    print(f"license: {evidence['license']} ({evidence['license_scope']})")
    print(f"weights: {evidence['weights_bytes']} B sha256 {evidence['weights_sha256']}")
    print(
        f"window: {evidence['symbol']} cutoff_index={evidence['cutoff_index']} "
        f"context_bars={evidence['context_bars']} horizon={evidence['horizon']} "
        f"data_class={evidence['data_class']}"
    )
    print(f"timesfm3 MAE: {evidence['mae_bps']:.2f} bps (naive in-window {evidence['naive_mae_bps']:.2f} bps)")
    for name, mae in RECORDED_MAE_BPS.items():
        print(f"recorded #240 {name} MAE: {mae:.2f} bps")
    print(
        f"latency: {evidence['latency_seconds']} s peak_rss: {evidence['peak_rss_mib']} MiB "
        f"device: {evidence['device']}"
    )
    print(f"evidence_hash: {evidence['evidence_hash']}")
    print(f"manifest: {manifest}")
    print(f"promotion: {evidence['promotion']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
