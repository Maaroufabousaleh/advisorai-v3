# Kronos-mini CPU inference — I4 missing pass (2026-12-29)

Machine-readable companion: `kronos-mini-cpu-2026-12-29.json`
(evidence_hash `ff77554228f6f379f495374d6c28b415b4c7a5753e7987d2f2484b243851405f`).

## Protocol (identical to #240)

One past-only window on the frozen **synthetic** SPY fixture
(`synthetic-daily-2015-2025-v1`, snapshot_hash
`4d30faa638c62190e91beca29a0ffac1ff664ed273ddae09d50ccd15dec35dad`):
cutoff_index 2847, 512-bar context, 21 realized steps scored. Kronos-mini
was sampled once per seed (T=1.0, top_k=0, top_p=0.9, sample_count=1) for
seeds 20261114/20261115/20261116; the headline forecast is the elementwise
sample mean across the 3 seeds. The naive-flat baseline repeats the cutoff
close (416.640227). This run closes the outstanding I4 inference pass for
mini noted in the qualification roster; it is single-window synthetic
evidence only.

## Safety / environment

CPU only. Every python invocation ran with
`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
OPENBLAS_NUM_THREADS=1 HF_HUB_OFFLINE=1` under `nice -n 15`. No GPU was
touched (`run_gpu_bench.py` not invoked), and no weights were downloaded:
mini and tokenizer loaded from the shared HF cache at their pinned
revisions. Torch 2.10.0+cpu, pandas 3.0.5 (repo venv). Upstream Kronos
code loaded by explicit file path from a local clone at the recorded pin
`67b630e67f6a18c9e9be918d9b4337c960db1e9a` (code only, not weights), via
the existing `_load_kronos_modules` loader. Entry point:
`run_kronos_mini_evidence()` in `advisorai.research.modelfabric`
(device forced to `"cpu"`), runner flag `--kronos-mini-only`.

## Checkpoint verification (fail-closed tensor match)

`verify_loaded_checkpoint` after `from_pretrained`, zero allowed
missing/unexpected prefixes:

| checkpoint | matched | missing | unexpected |
|---|---|---|---|
| Kronos-mini model (`f4e68697…`, 80 keys) | 80 | 0 | 0 |
| Kronos-Tokenizer-base (`0e011738…`, 96 keys) | 96 | 0 | 0 |

Exact match on both; a zero-match load would have hard-failed before any
inference. Weights: mini 16,440,776 B, sha256
`a7d5f37e2e9fbd9891f7d7d4f72574512dd1f704fee14223e0a8cd0fbf54197c`;
tokenizer 15,842,368 B, sha256
`59d85f6af76a2c3b8240ea06cb21db4213b4eeca053f246b23e29cf832fc6bee`.

## Results (sample-mean path vs naive-flat)

| metric | h8 | h21 |
|---|---|---|
| Kronos-mini MAE (bps) | 673.88 | 937.63 |
| naive-flat MAE (bps) | 205.50 | 107.83 |
| Kronos-mini directional acc | 0.125 | 0.429 |
| naive-flat directional acc | 0.000 | 0.000 |

Directional accuracy = fraction of the first h steps where
sign(pred − cutoff_close) equals sign(realized − cutoff_close).

Per-seed MAE h21: 976.09 / 1078.04 / 779.25 bps (seeds 20261114/15/16);
per-seed spread is wide, as expected for single samples at T=1.0, and the
mean path does not rescue it. Latency: load 0.159 s, predict
1.256 / 1.051 / 1.096 s per seed, 3.597 s total (load + 3 predicts).
Peak RSS 702 MiB. Non-finite forecast values: 0 across all 3 seeds.

## Roster disposition (this window only)

On this single synthetic window, Kronos-mini (937.63 bps h21, 3-seed
sample-mean, CPU) is much worse than the naive-flat 107.83 bps, worse
than Kronos-small's recorded single-window results (178.38 bps I4 CPU
single-seed; 178.65 bps #308 GPU fp32), and worse than Kronos-base in
#308 (737.59/700.17 bps) — protocols differ (mini is a 3-seed CPU mean;
base numbers are #308 GPU reps), so the comparison is indicative only.
**No promotion claim**: mini stays a challenger, small stays the Kronos
family member, base stays rejected-as-measured. A multi-window,
multi-sample trial would be required to change any of that; this pass
only completes the missing I4 evidence for mini, recorded as-is.
