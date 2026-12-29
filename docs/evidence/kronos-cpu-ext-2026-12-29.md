# Kronos-small CPU real-market origin extension — 2026-12-29

Machine-readable companion: `kronos-cpu-ext-2026-12-29.json`
(schema `advisorai.research.kronos-cpu-ext.v1`, status
`partial_completed_origins_only`, **0 of 6 preregistered origins completed —
no metrics claimed**).

## Preregistration (precedes run)

Distinct prereg commit `51620b928013fc772a245c590e8a3b36a5509254`
("prereg: Kronos-small CPU real-market origin extension") landed BEFORE
any extension origin was run. It adds `scripts/run_kronos_cpu_ext.py`
(header frozen there) and a `targets=` parameter on
`load_panels` in `scripts/run_kronos_real_bench.py` (default unchanged).
The runner HEAD-gates: it refuses unless `git HEAD` equals
`--require-head 51620b9...` and both scripts are clean vs HEAD.

Preregistered additional origins (in run order; last trading day
<= target; all distinct from #340's 8): 2017-06-30, 2018-06-29,
2019-06-28, 2020-06-30, 2021-06-30, 2022-03-31.

## Protocol (identical to #340, except Kronos-small only + CPU)

Manifest-verified Qlib provider (632 files verified; bars <= 2022-12-31
only), 512-bar context, 64-bar horizon, top-48 eligible by trailing-63d
dollar volume (PIT), 8 seeds `20261213..20261220`, sample_count=1,
T=1.0/top_k=0/top_p=0.9, primary forecast = seed-mean path. Metrics as
#340 (`score_panel`/`build_verdict`): MAE vs naive-flat (headline
comparator), rank IC, directional accuracy, coverage, net utility;
joint dual-win verdict vs momentum-sign. GPU safety hold from #340
(`blocked_gpu_safety_hold`) is still in force: the GPU worker path was
never invoked.

## CPU / checkpoint safety

Every python invocation: `CUDA_VISIBLE_DEVICES="" OMP/MKL/OPENBLAS_NUM_THREADS=1
HF_HUB_OFFLINE=1 nice -n 15` (fail-closed in-script; torch threads=1,
device `cpu`). No downloads: Kronos-small (98,980,656 B, sha256
`b082dfcb...`) and Kronos-Tokenizer-base (15,842,368 B, sha256
`59d85f6a...`) from the local HF cache at pinned revisions
(`901c26c...` / `0e011738...`). `verify_loaded_checkpoint` after
`from_pretrained`, zero allowed missing/unexpected: model 136/136
matched, tokenizer 96/96 matched, 0 missing, 0 unexpected. Load 0.41 s.
Upstream code `/tmp/kronos-src` at `67b630e...` by file path. Provider
`/home/maaro/omp-campaign3-data/qlib-universe` + manifest
`qlib-universe-manifest-rebuilt-2026-12-13.json` (632 files verified,
7.9 s panel load; all 6 panels n=48).

## Result: time-box partial — 0 origins completed, no metrics

| origin (target/cutoff) | seeds done | seed wall | disposition |
|---|---|---|---|
| 2017-06-30 | 1 of 8 | 1030.7 s (batch 48, horizon 64) | discarded incomplete, no metrics |

The first seed alone took 1030.7 s (total wall to discard decision
1067.9 s of the 1200 s / 20-min budget). Projected 8-seed origin cost
≈ 8 × 1030.7 s ≈ 8246 s (~137 min) at threads=1; the preregistered
projection gate discarded the origin and stopped the run. The single
completed seed path was discarded unscored — **no MAE, rank-IC, or
utility numbers are reported for any extension origin**, and the
`naive_flat_mae_wins: 0` in the JSON is an empty-set count, not a loss.
Remaining 5 origins were not attempted. No champion/promotion claim.

CPU threads=1 therefore cannot execute the exact #340 panel protocol
(48 assets × 8 seeds × 64 steps) inside a ~20-min box: one origin alone
projects to ~2.3 hours, all six to ~13.7 hours. Completing this
extension needs a GPU (still safety-hold-blocked), a longer explicitly
authorised CPU budget, or a newly preregistered smaller panel (a
protocol change, not done here).
