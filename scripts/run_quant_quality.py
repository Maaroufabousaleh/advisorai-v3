#!/usr/bin/env python3
"""Run the preregistered quant-quality study (2026-12-10). CPU, offline.

Usage:
    PYTHONPATH=src /mnt/c/projects/advisorai-v3/.venv/bin/python \
        scripts/run_quant_quality.py [--private-snapshot PATH] [--out PATH]

The private snapshot is READ-ONLY: only aggregate metrics and hashes are
written. Synthetic bars are regenerated in-process (hash-verified fixture).
Research evidence only — no promotion, no orders.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import tempfile
import time
from pathlib import Path

from advisorai.research.quant_quality import (
    canonical_payload,
    evaluate_series,
    load_bars_json,
    payload_sha256,
)
from advisorai.research.synthetic import materialize


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--private-snapshot",
        type=Path,
        default=Path.home() / "private-advisorai-data/etf-daily-2015-2025-v1",
        help="local private Yahoo snapshot (read-only; aggregates only)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("artifacts/quant-quality/20261210-v1/results.json"),
    )
    args = parser.parse_args()

    started = time.perf_counter()
    series_results = []

    with tempfile.TemporaryDirectory(prefix="quant-quality-synthetic-") as tmp:
        root = Path(tmp) / "synthetic-daily-2015-2025-v1"
        materialize(root)
        manifest = json.loads((root / "manifest.json").read_text())
        synth_bars = load_bars_json(root / "bars.json")
        for symbol in ("SPY", "TLT"):
            series_results.append(
                evaluate_series(symbol, synth_bars[symbol], dataset_label="synthetic-fixture")
            )
        print(f"synthetic manifest bars_sha256={manifest['bars_sha256']}")

    priv_manifest = json.loads((args.private_snapshot / "manifest.json").read_text())
    priv_bars = load_bars_json(args.private_snapshot / "bars.json")
    print(f"private manifest bars_sha256={priv_manifest['bars_sha256']}")
    for symbol in ("SPY", "TLT"):
        series_results.append(
            evaluate_series(symbol, priv_bars[symbol], dataset_label="real-private-snapshot")
        )

    payload = canonical_payload(series_results)
    digest = payload_sha256(series_results)
    assert hashlib.sha256(payload).hexdigest() == digest
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(payload)
    elapsed = time.perf_counter() - started
    rss_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    print(f"payload_sha256={digest}")
    print(f"wrote {args.out} bytes={len(payload)} elapsed_s={elapsed:.1f} peak_rss_mib={rss_mib}")
    for r in series_results:
        hold = r["forecast"]["holdout"]["21"]
        nets = {k: v["net_bps"] for k, v in r["trading"]["holdout"].items()}
        print(
            f"{r['dataset']} {r['symbol']} holdout21 MAE naive={hold['naive_zero']['mae_bps']} "
            + " ".join(f"{m}={hold[m]['mae_bps']}" for m in hold if m != "naive_zero")
        )
        print(f"  holdout net {nets}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
