# Autoresearch Campaign 5 — Sticky-Qlib Formal Closure (2026-12-29 preregistration, executed 2026-12-29)

Machine record: `autoresearch-campaign5-2026-12-29.json` (same dir).
Preregistration (distinct commit before the runner and any trial):
`docs/plans/autoresearch-campaign5-preregistration-2026-12-29.md`
(commit `96a70c8`; runner verifies the preregistration in HEAD before
executing, `preregistration_in_head_before_trials=true`, head at run
start `96a70c8…`). Executed **once** (evidence-exists guard in the
runner); termination is final — no rerun, no extension, no sweep.

Outcome: **1 trial attempted (trial_index 0), verdict DISCARD,
0 keeps, nothing promoted** (`promoted=false`; registry promotion
count 0 before and after). This is the formal campaign closure of
the #377 sticky-Qlib variant, whose screen was informational-only
and carried no campaign trial record. The preregistered expected
outcome (DISCARD) is exactly what the gates returned; no criterion
was tuned after seeing results.

## Harness sanity (same-run control)

Signals regenerated via the identical #375/#377 path
(`run_qlib_alpha158_screen.run_qlib_path`, seed 20261210, pyqlib
0.9.7, LightGBM best iterations 2016:6, 2017:29, 2018:1, 2019:7,
2020:3, 2021:40, 2022:24; 310,818 feature rows, label check
5.7e-08 — all identical to #375/#377). Same-run non-sticky control
reproduces #375 IC **exactly** (0.021544954659850776, delta 0.0),
and sticky/control IC equality held (fail-closed <1e-9 check):
sticky selection did not touch IC, attribution is clean. Manifest
632 files sha256-verified, 105 instruments, dev calendar
2010-01-04..2022-12-30, 363 intervals. Wall 52.3 s single-threaded
CPU-only (cap 900 s). Sealed 2023+ never read
(`bars_max_date=2022-12-30 ≤ window_end`).

## Gate legs (trial 0, verbatim frozen gates)

Adjusted floor = 0.03 + 0.001×0 = **0.030**; incumbent+0.005 ≈
**0.02285** (incumbent `mom12_1` re-evaluated: IC 0.01785, net
+417.42%, 5/7 folds, unchanged); net must beat EW +281.36%;
folds ≥ 4/7.

| Gate leg | Threshold | Sticky result | Verdict |
|---|---|---|---|
| Pooled IC ≥ adjusted floor | ≥ 0.030 | +0.02154 | **FAIL** |
| IC ≥ incumbent + 0.005 | ≥ 0.02285 (Δ +0.00370) | +0.02154 | **FAIL** |
| Pooled net > EW | > +281.36% | +464.04% | PASS |
| Fold wins vs EW | ≥ 4/7 | 4/7 | PASS |

Discard reasons recorded verbatim (`decide_verdict`):
`ic_below_adjusted_min:0.021544954659850776<0.0300`,
`ic_below_incumbent_plus_min_delta:0.021544954659850776<0.0228`
(display rounding). Overall: **DISCARD — 2 of 4 legs pass, both IC
legs fail**. Sticky turnover 170.85 (control 220.35, incumbent
42.10), max drawdown −50.35%, mean retained 10.56/20 per signal —
identical to #377, as expected for the frozen rule.

Per-fold sticky net / IC: 2016 +40.06%/+0.0248, 2017 +34.65%/+0.0153,
2018 +4.64%/+0.0203, 2019 +47.23%/+0.0430, 2020 +116.50%/+0.0486,
2021 +20.81%/+0.0129, 2022 −25.78%/−0.0162 (fold wins vs EW:
2016, 2018, 2019, 2020 = 4/7).

## Research Brain persistence

Single trial stored via the campaign `_store_trial` path
(`var/research-campaign5/research-registry.sqlite3`, gitignored):
factor `8a9dd9b6…` and experiment `80a2901e…`, both retrieved after
store with status **`rejected`** (`retrieval_all_true=true`);
registry counts factor 0→1, experiment 0→1, validation 0→0,
promotion 0→0. Code SHA-256
`7702d09cd5270f0c592313319c7df4fbe0f098ab2591e50144d44f7efe68e2ef`
(frozen #377 `sticky_weights` source by import). Executed once;
the evidence-exists guard blocks any second run under this
preregistration.

## Verdict

The #377 sticky rule fixes #375's net leg (+464.04% > incumbent
+417.42% > EW +281.36%) but its IC (+0.02154) fails both the
trial-adjusted floor (0.030) and the incumbent-delta leg (+0.005
required, +0.00370 delivered). **REJECTED at its registered form**
on this viewed, survivorship-HIGH dev window — formal closure
recorded, no tuning performed or authorised. Reopen only under a
new preregistration on PIT constituents with forward (post-2025)
evidence, and never by weakening the keep criteria.
