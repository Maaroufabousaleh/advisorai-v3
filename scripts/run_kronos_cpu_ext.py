#!/usr/bin/env python3
"""Kronos-small CPU real-market origin EXTENSION (preregistered BEFORE run).

PREREGISTRATION (frozen in this header; this file was committed as a
distinct prereg commit BEFORE any extension origin below was run; the
runner refuses to run unless ``git HEAD`` equals ``--require-head``
(the prereg commit) and this script plus ``run_kronos_real_bench.py``
are clean in the working tree):

Extension of the #340 real-market bench
(``docs/evidence/kronos-real-bench-2026-12-13.{md,json}``, status
``blocked_gpu_safety_hold`` — the GPU safety hold documented there is
still in force; this extension is CPU only and NEVER invokes the GPU
worker path of ``run_kronos_real_bench.py``).

- Additional origins (targets, in run order; each origin = last trading
  day <= target; all distinct from #340's 8 origins):
  2017-06-30, 2018-06-29, 2019-06-28, 2020-06-30, 2021-06-30, 2022-03-31.
- EXACT same protocol as #340 otherwise: manifest-verified Qlib provider,
  bars <= 2022-12-31 only, 512-bar context, 64-bar horizon, eligible iff
  every calendar bar in [cutoff-511, cutoff+64] present and finite (no
  fill), top-48 eligible by trailing-63d dollar volume at cutoff (PIT),
  Kronos-small only (NeoQuasar/Kronos-small@901c26c..., tokenizer
  0e011738...), 8 sampling seeds (SEEDS in run_kronos_real_bench.py),
  sample_count=1 per seed, batched over assets, primary forecast = mean
  over seed paths, T=1.0/top_k=0/top_p=0.9, manual_seed before every batch.
- Model is Kronos-small ONLY here (no base, no Chronos).
- Checkpoint fail-closed: ``verify_loaded_checkpoint`` (tensor match,
  zero allowed missing/unexpected) for model and tokenizer after
  ``from_pretrained``, from the local HF cache (no download); a mismatch
  hard-fails before inference. Checkpoint sizes+sha256 recorded.
- Baselines/metrics identical to #340 (``score_panel``): bps MAE vs
  cutoff close, directional accuracy, cross-sectional rank IC (Spearman
  of summed log return to t64), seed-envelope coverage, daily-rebalance
  net utility (10 bps/side). Headline comparator per assignment:
  naive-flat (MAE win = Kronos MAE < naive-flat MAE; naive-flat path-rank
  is degenerate/None and reported as such). Joint dual-win verdict rule
  identical to #340 (``build_verdict``): superior ONLY if joint
  rank-IC+net-utility wins vs momentum-sign in a majority of COMPLETED
  origins AND seed-stable per the derived thresholds. If not all 6
  origins complete within the time box, the verdict is over completed
  origins only and labelled partial; no partial-origin metrics are
  claimed for an origin discarded mid-run (timing only).
- CPU ONLY: requires env CUDA_VISIBLE_DEVICES="" and
  OMP/MKL/OPENBLAS_NUM_THREADS=1 (fail-closed), torch threads=1,
  device="cpu". Invoke every python under ``nice -n 15``.
- Time box: --time-budget-s (default 1200 = 20 min wall from process
  start, including provider verify + model load). Origins run in prereg
  order; after the first seed of an origin the projected origin cost is
  extrapolated from measured per-seed wall time and the run stops
  (discarding the incomplete origin) if completion would exceed budget.
  Completed origins are written incrementally to the evidence JSON.
- No champion/promotion claims beyond measured numbers.

Evidence: docs/evidence/kronos-cpu-ext-2026-12-29.{md,json}.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    if os.environ.get(_v) != "1":
        raise SystemExit(f"FAIL-CLOSED: {_v} must be '1' (CPU threads=1), got {os.environ.get(_v)!r}")
if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
    raise SystemExit(
        f"FAIL-CLOSED: CUDA_VISIBLE_DEVICES must be '' (CPU-only ext), got {os.environ.get('CUDA_VISIBLE_DEVICES')!r}"
    )
os.environ.setdefault("HF_HUB_OFFLINE", "1")

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

EXT_ORIGIN_TARGETS = (
    "2017-06-30",
    "2018-06-29",
    "2019-06-28",
    "2020-06-30",
    "2021-06-30",
    "2022-03-31",
)
EVIDENCE_SCHEMA = "advisorai.research.kronos-cpu-ext.v1"
GPU_HOLD_STATEMENT = (
    "GPU safety hold from #340 evidence (kronos-real-bench-2026-12-13, "
    "status blocked_gpu_safety_hold) still conceptually in force; this "
    "extension is CPU-only and never invokes the GPU worker path."
)


def _load_bench():
    spec = importlib.util.spec_from_file_location(
        "kronos_real_bench", REPO_ROOT / "scripts" / "run_kronos_real_bench.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["kronos_real_bench"] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--provider-root", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--kronos-src", type=Path, default=Path("/tmp/kronos-src"))
    ap.add_argument("--evidence-out", type=Path,
                    default=REPO_ROOT / "docs/evidence/kronos-cpu-ext-2026-12-29.json")
    ap.add_argument("--require-head", required=True,
                    help="prereg commit sha HEAD must equal (distinct commit before run)")
    ap.add_argument("--time-budget-s", type=float, default=1200.0)
    args = ap.parse_args()

    t_start = time.monotonic()
    head = _git("rev-parse", "HEAD")
    if head != args.require_head:
        raise SystemExit(f"FAIL-CLOSED HEAD gate: HEAD={head} != --require-head={args.require_head}")
    dirty = _git("status", "--porcelain", "--", "scripts/run_kronos_cpu_ext.py",
                 "scripts/run_kronos_real_bench.py")
    if dirty:
        raise SystemExit(f"FAIL-CLOSED dirty prereg scripts vs HEAD:\n{dirty}")

    bench = _load_bench()
    loaded = bench.load_panels(args.provider_root, args.manifest, targets=EXT_ORIGIN_TARGETS)
    panels = loaded.pop("panels")
    print(f"[cpu-ext] panels loaded in {time.monotonic()-t_start:.1f}s: "
          f"{[(p['target'], p['cutoff_date'], len(p['assets'])) for p in panels]}", flush=True)

    import random

    import pandas as pd
    import torch

    torch.set_num_threads(1)
    try:
        torch.set_num_interop_threads(1)
    except RuntimeError:
        pass
    from advisorai.research.modelfabric import _load_kronos_modules, verify_loaded_checkpoint

    loaded_k = _load_kronos_modules(args.kronos_src)
    if loaded_k is None:
        raise SystemExit(f"FAIL-CLOSED: upstream Kronos code not loadable from {args.kronos_src}")
    kronos_cls, tokenizer_cls, predictor_cls = loaded_k
    snap = bench._hf_snapshot_dir(bench.KRONOS_SMALL_REPO, bench.KRONOS_SMALL_REVISION)
    tok = bench._hf_snapshot_dir(bench.KRONOS_TOKENIZER_REPO, bench.KRONOS_TOKENIZER_REVISION)
    ckpt = {
        "model": {"repo": bench.KRONOS_SMALL_REPO, "revision": bench.KRONOS_SMALL_REVISION,
                  "bytes": (snap / "model.safetensors").stat().st_size,
                  "sha256": _sha256(snap / "model.safetensors")},
        "tokenizer": {"repo": bench.KRONOS_TOKENIZER_REPO, "revision": bench.KRONOS_TOKENIZER_REVISION,
                      "bytes": (tok / "model.safetensors").stat().st_size,
                      "sha256": _sha256(tok / "model.safetensors")},
    }
    t_load = time.monotonic()
    tokenizer = tokenizer_cls.from_pretrained(str(tok))
    model = kronos_cls.from_pretrained(str(snap))
    verification = {
        "model": verify_loaded_checkpoint(model, snap, context="kronos-small-cpu-ext"),
        "tokenizer": verify_loaded_checkpoint(tokenizer, tok, context="kronos-tokenizer-cpu-ext"),
    }
    predictor = predictor_cls(model, tokenizer, device="cpu", max_context=bench.CONTEXT_BARS)
    load_s = time.monotonic() - t_load
    print(f"[cpu-ext] loaded+verified in {load_s:.1f}s: {verification}", flush=True)

    evidence: dict[str, Any] = {
        "schema": EVIDENCE_SCHEMA,
        "status": "incomplete",
        "gpu_hold": GPU_HOLD_STATEMENT,
        "prereg": {
            "extension_origin_targets": list(EXT_ORIGIN_TARGETS),
            "protocol": "identical to #340 except Kronos-small only, CPU-only, additional origins",
            "context_bars": bench.CONTEXT_BARS, "horizon": bench.HORIZON,
            "panel_top_n": bench.PANEL_TOP_N, "seeds": list(bench.SEEDS),
            "time_budget_s": args.time_budget_s,
            "head_gate": {"require_head": args.require_head, "head": head},
        },
        "data": {k: loaded[k] for k in loaded},
        "checkpoint": ckpt,
        "checkpoint_verification": verification,
        "load_s": load_s,
        "device": "cpu", "torch_threads": torch.get_num_threads(),
        "origins_attempted": [], "scored": [], "discarded_incomplete": [],
        "wall_s": None,
    }

    def write_evidence() -> None:
        evidence["wall_s"] = time.monotonic() - t_start
        evidence["verdict"] = bench.build_verdict(evidence["scored"]) if evidence["scored"] else {"status": "no completed origins"}
        evidence["naive_flat_mae_wins"] = sum(
            1 for r in evidence["scored"]
            if r["per_model"]["kronos-small"]["mae_bps_mean"] < r["per_model"]["naive-flat"]["mae_bps_mean"]
        )
        evidence["status"] = (
            "complete_all_preregistered_origins"
            if len(evidence["scored"]) == len(EXT_ORIGIN_TARGETS)
            else "partial_completed_origins_only"
        )
        args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_out.write_text(
            json.dumps(evidence, indent=1, allow_nan=False), encoding="utf-8")

    stopped = False
    for panel in panels:
        if stopped:
            break
        assets = panel["assets"]
        frames = [pd.DataFrame({k: a[k] for k in ("open", "high", "low", "close", "volume")}) for a in assets]
        x_ts = [pd.Series(pd.to_datetime(a["context_dates"])) for a in assets]
        y_ts = [pd.Series(pd.to_datetime(a["realized_dates"])) for a in assets]
        per_seed: list[dict[str, list[float]]] = []
        seed_times: list[float] = []
        origin_t0 = time.monotonic()
        discarded = False
        for seed in bench.SEEDS:
            # Projected-cost gate BEFORE spending a seed (after first seed measured).
            if seed_times:
                avg = statistics.fmean(seed_times)
                projected_finish = (time.monotonic() - t_start) + avg * (len(bench.SEEDS) - len(per_seed))
                if projected_finish > args.time_budget_s:
                    discarded = True
                    break
            random.seed(seed)
            torch.manual_seed(seed)
            ts = time.monotonic()
            preds = predictor.predict_batch(
                frames, x_ts, y_ts, pred_len=bench.HORIZON, T=1.0, top_k=0, top_p=0.9,
                sample_count=1, verbose=False,
            )
            seed_times.append(time.monotonic() - ts)
            per_seed.append({a["symbol"]: [float(v) for v in p["close"].tolist()]
                              for a, p in zip(assets, preds, strict=True)})
            print(f"[cpu-ext] {panel['cutoff_date']} seed={seed} {seed_times[-1]:.1f}s "
                  f"(elapsed {time.monotonic()-t_start:.1f}s)", flush=True)
            if not all(all(v == v and abs(v) != float("inf") for v in path) for path in per_seed[-1].values()):
                raise SystemExit("FAIL-CLOSED: non-finite forecast path")
        if discarded or len(per_seed) != len(bench.SEEDS):
            evidence["origins_attempted"].append({
                "target": panel["target"], "cutoff_date": panel["cutoff_date"],
                "status": "discarded_incomplete_timebox", "seeds_completed": len(per_seed),
                "seed_wall_s": seed_times, "origin_wall_s": time.monotonic() - origin_t0,
                "metrics_claimed": False})
            write_evidence()
            stopped = True
            break
        forecasts: dict[str, Any] = {"kronos-small": {}}
        base: dict[str, Any] = {n: {} for n in ("naive-flat", "naive-drift", "momentum-sign")}
        for a in assets:
            for name, path in bench.baseline_paths(a["close"], a["cutoff_close"]).items():
                base[name][a["symbol"]] = {"path": path}
            seed_paths = [sp[a["symbol"]] for sp in per_seed]
            mean_path = [statistics.fmean(p[t] for p in seed_paths) for t in range(bench.HORIZON)]
            forecasts["kronos-small"][a["symbol"]] = {"path": mean_path, "seed_paths": seed_paths}
        forecasts.update(base)
        scored_row = bench.score_panel(panel, forecasts)
        scored_row["seed_wall_s"] = seed_times
        scored_row["origin_wall_s"] = time.monotonic() - origin_t0
        evidence["scored"].append(scored_row)
        evidence["origins_attempted"].append({
            "target": panel["target"], "cutoff_date": panel["cutoff_date"],
            "status": "completed", "seeds_completed": len(per_seed),
            "seed_wall_s": seed_times, "origin_wall_s": scored_row["origin_wall_s"]})
        write_evidence()
        print(f"[cpu-ext] COMPLETED {panel['cutoff_date']} in {scored_row['origin_wall_s']:.1f}s", flush=True)

    write_evidence()
    print(f"[cpu-ext] wrote {args.evidence_out} status={evidence['status']} "
          f"completed={len(evidence['scored'])}/{len(EXT_ORIGIN_TARGETS)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
