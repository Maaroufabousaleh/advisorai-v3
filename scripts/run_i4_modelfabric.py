#!/usr/bin/env python3
"""Run I4 model-fabric evidence: LightGBM shadow vs deterministic baseline.

Usage:
    PYTHONPATH=src .venv/bin/python scripts/run_i4_modelfabric.py \
        --snapshot data/research-replay/snapshots/synthetic-daily-2015-2025-v1 \
        [--out artifacts/native-delivery/I4/<run-id>]

Writes manifest.json (immutable evidence) plus registry sqlite under --out.
Synthetic frozen fixture by default; this is research evidence, not promotion.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from advisorai.research.modelfabric import (
    run_chronos_evidence,
    run_finbert_evidence,
    run_kronos_evidence,
    run_kronos_mini_evidence,
    run_lightgbm_evidence,
    run_ttm_evidence,
)


def _default_hf_cache() -> Path | None:
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home) / "hub"
    default = Path.home() / ".cache" / "huggingface" / "hub"
    return default if default.exists() else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=Path("data/research-replay/snapshots/synthetic-daily-2015-2025-v1"),
    )
    parser.add_argument("--symbols", default="SPY")
    parser.add_argument("--out", type=Path, default=None, help="evidence output directory")
    parser.add_argument("--runtime-root", type=Path, default=Path("model_runtimes"))
    parser.add_argument(
        "--chronos-only",
        action="store_true",
        help="run only the Chronos-2-small evidence pass (local HF cache, CPU)",
    )
    parser.add_argument("--chronos-device", default="cpu")
    parser.add_argument(
        "--ttm-only",
        action="store_true",
        help="run only the TTM-R2 evidence pass (local HF cache, CPU)",
    )
    parser.add_argument(
        "--kronos-only",
        action="store_true",
        help="run only the Kronos-small evidence pass (local HF cache, CPU)",
    )
    parser.add_argument(
        "--kronos-mini-only",
        action="store_true",
        help="run only the Kronos-mini CPU 3-seed sample-mean evidence pass (local HF cache)",
    )
    parser.add_argument(
        "--kronos-src",
        type=Path,
        default=None,
        help="local clone of github.com/shiyu-coder/Kronos (model package)",
    )
    parser.add_argument(
        "--finbert-only",
        action="store_true",
        help="run only the FinBERT sentiment evidence pass (synthetic headlines)",
    )
    args = parser.parse_args()

    out = args.out or Path("artifacts/native-delivery/I4/manual")
    out.mkdir(parents=True, exist_ok=True)
    if args.chronos_only:
        chronos = run_chronos_evidence(
            snapshot_root=args.snapshot,
            symbol=args.symbols.split(",")[0].strip(),
            hf_cache_root=_default_hf_cache(),
            device=args.chronos_device,
        )
        (out / "manifest.json").write_text(
            json.dumps(chronos, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"I4 Chronos weights_sha256={chronos['weights_sha256']} "
            f"mae_bps={chronos['mae_bps']:.2f} naive_mae_bps={chronos['naive_mae_bps']:.2f} "
            f"latency_s={chronos['latency_seconds']} evidence_hash={chronos['evidence_hash']}"
        )
        print(f"manifest: {out / 'manifest.json'}")
        return 0
    if args.ttm_only:
        ttm = run_ttm_evidence(
            snapshot_root=args.snapshot,
            symbol=args.symbols.split(",")[0].strip(),
            hf_cache_root=_default_hf_cache(),
            device=args.chronos_device,
        )
        (out / "manifest.json").write_text(
            json.dumps(ttm, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"I4 TTM weights_sha256={ttm['weights_sha256']} "
            f"mae_bps={ttm['mae_bps']:.2f} naive_mae_bps={ttm['naive_mae_bps']:.2f} "
            f"latency_s={ttm['latency_seconds']} evidence_hash={ttm['evidence_hash']}"
        )
        print(f"manifest: {out / 'manifest.json'}")
        return 0
    if args.kronos_only:
        kronos = run_kronos_evidence(
            snapshot_root=args.snapshot,
            symbol=args.symbols.split(",")[0].strip(),
            hf_cache_root=_default_hf_cache(),
            kronos_src=args.kronos_src,
            device=args.chronos_device,
        )
        (out / "manifest.json").write_text(
            json.dumps(kronos, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"I4 Kronos weights_sha256={kronos['weights_sha256']} "
            f"mae_bps={kronos['mae_bps']:.2f} naive_mae_bps={kronos['naive_mae_bps']:.2f} "
            f"latency_s={kronos['latency_seconds']} evidence_hash={kronos['evidence_hash']}"
        )
        print(f"manifest: {out / 'manifest.json'}")
        return 0
    if args.kronos_mini_only:
        kronos_mini = run_kronos_mini_evidence(
            snapshot_root=args.snapshot,
            symbol=args.symbols.split(",")[0].strip(),
            hf_cache_root=_default_hf_cache(),
            kronos_src=args.kronos_src,
        )
        (out / "manifest.json").write_text(
            json.dumps(kronos_mini, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"I4 Kronos-mini weights_sha256={kronos_mini['weights_sha256']} "
            f"mae_bps_h21={kronos_mini['mae_bps_h21']:.2f} mae_bps_h8={kronos_mini['mae_bps_h8']:.2f} "
            f"naive_mae_bps={kronos_mini['naive_mae_bps']:.2f} "
            f"latency_s={kronos_mini['latency_seconds']} evidence_hash={kronos_mini['evidence_hash']}"
        )
        print(f"manifest: {out / 'manifest.json'}")
        return 0
    if args.finbert_only:
        finbert = run_finbert_evidence(
            hf_cache_root=_default_hf_cache(), device=args.chronos_device
        )
        (out / "manifest.json").write_text(
            json.dumps(finbert, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"I4 FinBERT weights_sha256={finbert['weights_sha256']} "
            f"agreement={finbert['agreement_count']}/3 "
            f"latency_s={finbert['latency_seconds']} evidence_hash={finbert['evidence_hash']}"
        )
        print(f"manifest: {out / 'manifest.json'}")
        return 0
    evidence = run_lightgbm_evidence(
        snapshot_root=args.snapshot,
        registry_path=out / "registry.sqlite3",
        symbols=tuple(s.strip() for s in args.symbols.split(",") if s.strip()),
        runtime_root=args.runtime_root,
        hf_cache_root=_default_hf_cache(),
    )
    (out / "manifest.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    lgbm = evidence["lightgbm"]["exposures"][0]
    naive = evidence["deterministic_baseline"]["exposures"][0]
    print(
        f"I4 LightGBM checkpoint={evidence['lightgbm']['identity']['checkpoint_hash'][:16]}… "
        f"obs={lgbm['observations']} abstentions={lgbm['abstentions']} "
        f"mae_bps={lgbm['mae_bps']} net={lgbm['net_utility_bps']} "
        f"baseline_net={lgbm['baseline_net_bps']} quarantined={lgbm['quarantined']}"
    )
    print(
        f"I4 naive baseline net={naive['net_utility_bps']} mae_bps={naive['mae_bps']} "
        f"evidence_hash={evidence['evidence_hash']}"
    )
    for cand in evidence["weights"]["candidates"]:
        print(
            f"I4 weights {cand['candidate']}: {cand['status']} "
            f"missing={len(cand['missing_artifacts'])} "
            f"registry_weight_bytes={cand['registry_weight_bytes']}"
        )
    print(f"manifest: {out / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
