"""Qlib Alpha158 feature smoke over the built universe provider (no model, no claims).

Initialises Qlib against artifacts/qlib-universe/qlib_provider, materialises the
upstream Alpha158 handler over every instrument in the provider for a bounded
sample window, and reports per-instrument finite-feature coverage. This proves
the provider dump is consumable by real Qlib feature computation at universe
scale (>=20 assets required); it fits no model and makes no return claim, so the
viewed 2023-2025 window is never used as evidence here.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="artifacts/qlib-universe/qlib_provider")
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default="2024-12-31")
    ap.add_argument("--min-finite-rows", type=int, default=100)
    ap.add_argument("--out", default="artifacts/qlib-universe/smoke-evidence.json")
    args = ap.parse_args()

    import qlib
    from qlib.contrib.data.handler import Alpha158
    from qlib.data.dataset import DatasetH

    provider = Path(args.provider)
    instruments = []
    for line in (provider / "instruments" / "all.txt").read_text().splitlines():
        if line.strip():
            instruments.append(line.split("\t")[0].strip().upper())
    qlib.init(provider_uri=str(provider), region="us")
    handler = Alpha158(
        instruments=instruments,
        start_time=args.start,
        end_time=args.end,
        label=(["Ref($close, -1)/$close - 1"], ["LABEL0"]),
    )
    dataset = DatasetH(handler=handler, segments={"sample": (args.start, args.end)})
    df = dataset.prepare("sample", col_set=["feature"], data_key="learn")
    per_instrument = {}
    features = [c for c in df.columns]
    for sym in instruments:
        sub = (
            df.xs(sym, level="instrument")
            if sym in df.index.get_level_values("instrument")
            else None
        )
        if sub is None or len(sub) == 0:
            per_instrument[sym] = {"rows": 0, "finite_rows": 0}
            continue
        finite = (
            int(
                sub[features].replace([float("inf"), float("-inf")], None).notna().all(axis=1).sum()
            )
            if len(features)
            else 0
        )
        per_instrument[sym] = {
            "rows": int(len(sub)),
            "finite_rows": finite,
            "finite_share": (finite / len(sub)) if len(sub) else 0.0,
        }
    ok = sorted(s for s, v in per_instrument.items() if v["finite_rows"] >= args.min_finite_rows)
    evidence = {
        "provider": str(provider),
        "instruments_in_provider": len(instruments),
        "sample_window": [args.start, args.end],
        "feature_columns": len(features),
        "rows_materialised": int(len(df)),
        "instruments_with_min_finite_rows": ok,
        "instruments_passing_count": len(ok),
        "min_finite_rows_required": args.min_finite_rows,
        "per_instrument": per_instrument,
        "verdict": "PASS" if len(ok) >= 20 else "FAIL",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, indent=1, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                k: evidence[k]
                for k in (
                    "instruments_in_provider",
                    "feature_columns",
                    "rows_materialised",
                    "instruments_passing_count",
                    "verdict",
                )
            },
            indent=1,
        )
    )
    if evidence["verdict"] != "PASS":
        raise SystemExit("smoke failed: fewer than 20 instruments with finite Alpha158 features")


if __name__ == "__main__":
    main()
