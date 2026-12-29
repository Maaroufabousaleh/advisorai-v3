# Negative-results log (permanent)

Durable record of rejected candidates and null results. A candidate listed
here is **REJECTED FOR PROMOTION** for the stated scope; it may be reopened
only on the stated evidence. Entries are append-only: corrections are new
dated notes, never edits that erase a prior verdict. Research results
only — nothing here is trading authority or forward evidence.

## NR-2026-12-10-01 — Quant-quality study: no candidate passes (2026-12-10)

Preregistration: `quant-quality-preregistration-2026-12-10.md` (committed
before any run; two deviations logged in-doc, incl. one discarded buggy
run). Runner: `scripts/run_quant_quality.py`; module
`advisorai.research.quant_quality`. Datasets: synthetic fixture
(SYNTHETIC, `4d30faa6…35dad`) and private Yahoo snapshot (REAL PRIVATE,
READ-ONLY, aggregates only, `86183246…1e3`). 120 paired month-end cutoffs
per symbol/dataset; windows screen 2015–2019 / validation 2020–2022 /
holdout 2023–2025; horizons 1/5/21; costs SPY 4, TLT 5 bps.

**Private holdout, h=21 (primary):**

| Model | SPY MAE | TLT MAE | SPY net | TLT net |
|---|---:|---:|---:|---:|
| naive_zero | 309.73 | 329.37 | 0.00 | 0.00 |
| momentum_drift | 285.53 | 340.90 | 5136.45 | −907.61 |
| ewma63 | 279.93 | 354.50 | 3641.80 | −3738.78 |
| ridge | 291.69 | 337.19 | 3139.88 | −2288.08 |
| lightgbm | 291.95 | 367.89 | 5864.79 | −3221.08 |
| buy-and-hold | — | — | 5327.27 | −1571.58 |

MAE/net in bps. Validation pooled h=21 MAE: every model 459.7–466.9 vs
naive 457.38. **Gate C1/C2/C3 (preregistered): all four candidates fail
all three criteria → REJECTED FOR PROMOTION.** Honest positives, both
single-symbol/single-window: LightGBM SPY holdout net beats buy-and-hold
(5864.79 > 5327.27) and all models beat naive MAE on SPY holdout (drift).
Neither survives the both-symbols gate (TLT: every model worse than naive
MAE and worse than buy-and-hold net except momentum on net-vs-zero).

Hypothesis verdicts: H1 supported with drift caveat (synthetic daily-return
autocorr |r| ≤ 0.015 at lags 1/5/21 both symbols; ridge's synthetic-SPY
edge is its intercept absorbing the fixture's 3 bps/day drift — on
zero-drift synthetic TLT every model loses to naive in holdout). H2
supported (private SPY gains are drift-shaped; TLT has none to harvest).
H3 supported on real data (high-vol tercile MAE largest for all models;
on TLT every model is worse than naive there), not on the i.i.d. synthetic
fixture. H4 unfalsified by scope (foundation models not rerun; their
n=1-window status unchanged). H5 partially supported (LightGBM turnover
drag 52–155 bps/window is real but small vs gross shortfalls of thousands
of bps — wrong direction, not costs, is the root cause).

Reproducibility: payload sha256 `91b98fd512797e8599d14d35389242ca9175d51528d71ce2d3970474f7e0977e`;
two independent runs byte-identical; CPU elapsed ~35 s, peak RSS ~427 MiB.
Reopen trigger: forward (post-2025) paper evidence under a new
preregistration — historical holdout evidence cannot reopen a candidate.

## NR-2026-12-10-02 — PR #240 foundation/TTM/Kronos/LightGBM (2026-12-10)

Source: PR #240 (I4 model fabric, synthetic fixture only). LightGBM shadow
net 6972.87 < buy-and-hold 7185.51 bps → no marginal value (already
recorded `adds_marginal_value=false`). TTM-R2 single-window MAE 153.16 and
Kronos-small 178.38 vs naive 107.83 bps → worse than naive on the only
window run. Chronos-2-small 107.43 vs 107.83 bps (n=1 window) → INCONCLUSIVE,
not a pass. Scope: synthetic single-window evidence; no promotion claimed
by the source PR and none granted here.

## NR-2026-12-10-03 — I7 Qlib 2-asset daily top-1 strategy (audit 2026-12-10)

Source: PR #242 spike (`scripts/run_i7_qlib_benchmark.py`), audited in
`docs/plans/i7-qlib-audit-2026-12-10.md`. Scope is the *strategy* only
(Alpha158 + LightGBM daily top-1 on SPY/TLT, 2023–2025 VIEWED window);
the Qlib framework integration itself passes as an engineering spike
and is **not** rejected by this entry.

Corrected like-for-like accounting on the recorded predictions:
compounded net +1841.30 bps vs SPY buy-and-hold +8767.23 bps (net of
entry+exit +8752.22); lag-1-close execution +1550.01; next-open
open-to-open +3727.16 — all variants lose to SPY buy-and-hold.
Arithmetic-sum strategy totals in the original record (+2063.63 net)
were compared against a compounded buy-and-hold; correction widens
the gap. Rank IC 350+/320−/80 tie days (mean +0.040 is a tie artefact,
hit-rate 46.67%); 2-asset `CSZScoreNorm` collapses labels to ±0.707107;
model early-stops at iteration 1 (valid L2 worsens thereafter);
turnover/cost arithmetic reconciles exactly (505 units = 1 + 2×252
switches, 2272.00 bps) but consumes 52% of arithmetic gross.

**REJECTED FOR PROMOTION** in the tested scope. Reopen trigger: wide
universe (dozens of names), preregistered compounded accounting with
next-open-or-later execution and horizon-purged walk-forward splits,
and a fresh forward (post-2025) holdout under a new preregistration.
The viewed 2023–2025 window cannot reopen this candidate.

## NR-2026-12-10-04 — No-key free sources carry no delisted daily bars (2026-12-10)

REJECTED FOR PROMOTION as a survivorship mitigation: building delisted coverage
into the I7 universe v1 from legally accessible no-key sources. Evidence
(`docs/evidence/qlib-universe-source-evaluation-2026-12-10.md`): Yahoo chart
HTTP 404 for all 17 attempted delisted tickers (acquired and failed names alike);
Nasdaq API `Symbol not exists` for TWTR/ATVI; Stooq per-ticker CSVs behind a
JavaScript proof-of-work gate that still answered `Access denied` after solving
and in a real Chromium session (quote search: TWTR.US does not exist), with its
603 MB bulk US file behind a captcha and redistribution barred by its terms.
Result: universe v1 is 105 present-day tickers with **0 delisted** — HIGH residual
survivorship bias, not PIT membership. This rejects the *data route*, not Qlib
as a framework and not any strategy (no model was fitted on this universe).
Reopen trigger: licensed PIT constituents + delisted bars (paid procurement
decision), or explicit Stooq bulk consent — never gate circumvention.
SEC EDGAR identity metadata remains adopted (CIKs resolved 15/17 delisted names).

## NR-2026-12-10-05 — Qlib corrected experiment: no 105-ticker strategy passes the preregistered gate (2026-12-11)

Preregistration: `qlib-corrected-experiment-preregistration-2026-12-10.md`
(committed before any run; deviations D0/D1 logged there). Results:
`qlib-corrected-experiment-results-2026-12-10.md`. Universe: 105
present-day tickers (HIGH survivorship bias, 0 delisted), walk-forward
folds 2016–2025 within VIEWED data, next-open execution, 5 bps costs,
compounded accounting. Pooled compounded net / mean weekly IC:
Top20-LGBM eq +860.49% / +0.0125 (costs 3218.0 bps, maxDD −53.19%);
Top20-Ridge eq +941.81% / +0.0187 (3401.5 bps, −47.34%); vol-scaled
variants strictly worse (+751.55% / +789.42%); momentum-252 baseline
+880.37% / +0.0070 (571.5 bps); buy-and-hold EW +621.21%.

Preregistered gate (H1 IC>0.02 AND H2 beat both baselines): LGBM fails
H1 and H2 (loses to momentum); Ridge passes H2 but fails H1 by 0.0013
(+0.0187 < 0.02, applied as registered). **No candidate passes →
Top20-LGBM, Top20-Ridge and both vol-scaled variants REJECTED FOR
PROMOTION in this scope.** A first completed run with an
execution-day accounting bug (Deviation D1: LGBM −79.00%, BH-EW 0.00%)
was superseded in full by the corrected rerun and is recorded only as
a superseded artefact. This entry rejects the *strategies*; the Qlib
framework execution itself passed (manifest-verified provider,
aligned labels, deterministic refit diff 0.0).
Reopen trigger: licensed PIT constituents incl. delisted names under a
new preregistration with forward (post-2025) paper evidence — the
viewed, survivorship-biased window cannot reopen these candidates.

## NR-2026-12-10-06 — RD-Agent (I7): DEFERRED, discovery untested (2026-12-10)

Preregistration: `rdagent-spike-preregistration-2026-12-10.md`; memo:
`rdagent-spike-verdict-2026-12-10.md`. Runner:
`scripts/run_i7_rdagent_spike.py` (rdagent==1.0.0, isolated Python 3.11
venv 1.6 GiB, pandas pinned 2.2.3 — fresh-resolved pandas 3.1.2 breaks
its pandarallel runner import).

**REJECTED FOR PROMOTION / DEFERRED for the stated scope.** The core
discovery loop (hypothesis generation, CoSTEER coding, LLM evaluators,
summarizer) requires credentialed LiteLLM chat+embedding models; with
no key in the agent env a $0 probe failed `Missing credentials` after
10 retries — no paid call, no secret sourced. The credential-free
slice (six non-LLM evaluators + `deduplicate_new_factors`) ran on the
preregistered labeled SYNTHETIC fixture and exactly reproduced the
manual loop (best `px_dev_ma20`, step compounded net +45.96%, identical
costs) at ~3x wall-clock (18-21 s vs 6.1-6.6 s, 16 candidates, peak RSS
~543-551 MiB both). Framework feasibility with credentials and
proposal quality are **untested** — this entry rejects only promoting
RD-Agent into the active plan/venvs on current evidence.
Reopen trigger: the memo's bounded credentialed proposal (owner-capped
spend, <=20 proposals, withheld final window, independent Nautilus
replay), or an upstream release pinning pandas support.

## NR-2026-12-10-07 — CVXPY mean-variance weighting of Top20 signals fails the gate (2026-12-11)

Preregistration: `qlib-cvxpy-experiment-preregistration-2026-12-11.md`
(committed before any run, no deviations); results:
`qlib-cvxpy-experiment-results-2026-12-11.md`. Identical #263 signals
on the VIEWED 2016–2025 window; weights from the AdvisorAI
`PortfolioOptimizerPort.solve_mean_variance` (CVXPY 1.9.4/CLARABEL in
the shared venv, scope-enabled in-run) at the single preregistered
point γ=2.0, max_weight=0.20, max_turnover L1≤1.0, in-objective cost
5 bps; 515/518 solves optimal, 3 counted equal-weight fallbacks.
Pooled compounded net **+378.64%** (gross +481.65%, Sharpe 0.748,
maxDD −43.40%, costs 1948.8 bps) vs equal-weight Top20-LGBM
**+860.49%** and momentum-252 **+880.37%** recomputed in-stage
exactly (signal IC +0.0124524 unchanged).

Gate (beat equal-weight AND momentum on compounded net, IC>0.02):
**all three legs FAIL → CVXPY-weighted Top20-LGBM REJECTED FOR
PROMOTION in this scope.** The optimizer cuts turnover/costs but its
variance term surrenders ~744 pp of gross return vs equal-weight.
This rejects the *weighting strategy at the registered parameter
point*; the CVXPY framework execution itself passed. Even a gate
pass would not have been promotion (forward holdout required).
Reopen trigger: new preregistration on PIT constituents with forward
(post-2025) paper evidence; γ must not be tuned on this viewed
window. (Number allocated -07 per coordinator: -06 is reserved by an
in-flight entry.)

## NR-2026-12-11-08 — TimesFM 3 spike blocked before inference by size+license (2026-12-11)

Registry metadata at the pinned checkpoint in `model_runtimes/timesfm3-research/`
and repo governance (`google/timesfm-3.0-pytorch@297aa8f8…`, fetched
2026-12-11 via HF `?blobs=true`): `model.safetensors` **1,322,898,824 B** —
over the spike's 600 MB download budget — under the **TimesFM
Non-Commercial License v1.0** (research/non-commercial use only; repo
governance already classes these weights `NON_COMMERCIAL_WEIGHTS`,
research challenger only, no production/execution use). No download was
performed and no forward pass ran on the Chronos/TTM/Kronos synthetic
window (cutoff 2847, naive MAE 107.83 bps), so TimesFM3 quality is
**INCONCLUSIVE — not rejected on merit, and rejected for promotion in
this scope** under the budget+license constraints. Framework-vs-strategy
separation: the existing challenger adapter/governance/PIT contracts are
untouched; this spike neither qualifies nor disqualifies the framework.
Blocker record: `timesfm3_blocker_evidence()` in
`advisorai.research.modelfabric` (status `BLOCKED_SIZE_BUDGET`, tests
skip-guarded, no downloads in tests).
Reopen trigger: explicit budget decision for a 1.32 GB one-time download
plus license review confirming the intended use is non-commercial
research (or a commercial license), then one recorded past-only forward
pass on the same window vs naive 107.83 bps — before any roster or
promotion discussion.

## NR-2026-12-11-09 — TimesFM 3 measured on the #240 window: worse than naive, rejected for promotion in this scope (2026-12-11)

Supersedes the reopen trigger in NR-2026-12-11-08 for research scope only:
the owner waived the size/license blockers for a recorded research run
(no promotion claim). Checkpoint
`google/timesfm-3.0-pytorch@297aa8f81ab7e152fa70c00de64e2da596d50572`
downloaded once into the shared HF cache (`model.safetensors`
1,322,898,824 B, sha256 `a7592b0a…9da`; TimesFM Non-Commercial License
v1.0 — research/non-commercial only, recorded in evidence). Runner:
`scripts/run_timesfm_forward.py` via `run_timesfm3_evidence()` in
`advisorai.research.modelfabric` (status `MEASURED_RESEARCH_ONLY`;
`timesfm==3.0.2` into the shared venv, torch 2.10.0+cpu). One past-only
forward pass on the identical PR #240 synthetic window (SPY, cutoff
2847, 512-bar context, 21 steps, quantile-median): **TimesFM3 MAE
110.61 bps vs naive 107.83 bps** — worse than naive by 2.78 bps on the
only window run (Chronos-2-small 107.43, TTM-R2 153.16, Kronos-small
178.38 bps for context). Load+predict 6.88 s CPU, peak RSS 2,877 MiB,
evidence hash `7b87c372…8da7`.

**REJECTED FOR PROMOTION in this scope.** Single-window synthetic
evidence cannot qualify any foundation model for promotion in either
direction; on this window TimesFM3 does not beat naive. Framework
execution itself passed (real forward pass, typed evidence, fail-closed
quarantine otherwise) — this entry rejects promotion, not the
framework. Reopen trigger: multi-window preregistered evidence with a
forward (post-2025) holdout, under a license permitting the intended
use (commercial license or Google Cloud terms) — the viewed synthetic
window cannot reopen it.

## NR-2026-12-11-10 — Simple baselines: no textbook signal passes the dev-fold gate (2026-12-11)

Preregistration: `simple-baselines-preregistration-2026-12-11.md`
(committed `87dbe1d` before any run; deviations D1 data-provenance
rebuild, D2 serialization crash, D3 ISO-week signal ordering logged
there). Results: `simple-baselines-results-2026-12-11.md`. Four
closed-form signals (12-1 momentum, 21d reversal, 63d momentum,
inverse-60d-vol), Top20 equal-weight, weekly next-open execution,
5 bps, on the 105-ticker universe (HIGH survivorship bias, 0
delisted) over **development folds 2016–2022 only** (2023–2025
CONSUMED/VIEWED, untouched holdout = post-2025, no data yet).
Pooled mean rank IC / compounded net / fold wins vs EW-universe BH
(+281.36% pooled): mom12_1 +0.0179 / +417.42% / 5-of-7; rev21
+0.0087 / +288.00% / 2-of-7; mom63 +0.0034 / +348.65% / 4-of-7;
lowvol60 −0.0127 / +167.28% / 2-of-7.

Preregistered gate (pooled IC ≥ 0.02 AND beat EW net in a majority
of folds): mom12_1 and mom63 pass the fold leg but fail IC; rev21
and lowvol60 fail both. **All four signals REJECTED FOR PROMOTION
in this scope.** No promotion was possible regardless of outcome.
Framework execution passed (manifest-verified rebuilt provider —
385/632 price files differ from the committed #262 manifest by a
same-day Yahoo adjclose revision, disclosed as D1; deterministic
reruns); this rejects the *signals at their registered definitions
on this viewed, survivorship-biased window*, not the accounting
framework. Reopen trigger: new preregistration on PIT constituents
incl. delisted names with forward (post-2025) paper evidence; these
definitions must not be tuned on this viewed window.

## NR-2026-12-11-11 — Paper→code demonstrator: Hermes vol-scaled 12-1 momentum candidate rejected (2026-12-11)

Evidence: `paper-code-demonstrator-2026-12-11.md`; machine record
`../evidence/paper-code-demonstrator-2026-12-11.json`. Real MOP (2012)
paper via OpenAlex (abstract-only, PDF 403 paywall recorded), real
Hermes candidate (`muse-ember-1.1:free`, 2 calls, artifact SHA-256
`e8d2a158…ed88`) implementing exactly
`(close[t−21]/close[t−252]−1)/trailing-60d vol`, executed only in a
no-network bwrap sandbox, evaluated under identical #276 accounting on
dev folds 2016–2022 (2023+ truncated away). Pooled rank IC +0.0152,
net +391.67%, 5/7 fold wins vs EW (+281.36%); same-run mom12_1 baseline
reproduces #276 exactly (+0.0179, +417.42%).

Preregistered gate (IC ≥ 0.02 AND fold majority): fold leg passes,
IC leg fails. **REJECTED FOR PROMOTION in this scope** (persisted in
Research Brain as REJECTED factor/experiment/validation). Volatility
scaling degraded rank IC vs plain 12-1 momentum on this viewed,
survivorship-biased window. Framework execution passed end-to-end;
this rejects the candidate at its registered definition, not the
paper→code→experiment workflow. Reopen trigger: new preregistration
on PIT constituents with forward (post-2025) evidence; do not tune on
this viewed window.

## NR-2026-12-11-12 — Autoresearch campaign 1: no keep; generator-side failures dominate (2026-12-11)

Evidence: `../evidence/autoresearch-campaign1-2026-12-11.md` (+ same-name
JSON). Preregistered before any trial (commit `21658a0`): families
{vol-scaled momentum horizons, short-term reversal horizons,
liquidity-conditioned momentum, low-vol}; budgets trials ≤12,
upstream calls ≤40, wall ≤1800 s, $0. One bounded run through the #304
loop with generation via the #303 isolated-netns relay pattern
(declared deviation from the share-net demonstrator wiring): 9
trials, 0 keeps, loop calls 37 / observed upstream 16, wall 1326 s,
$0 on the `:free` upstream, promoted=false, registry factor/experiment
0→9, promotion 0→0.

Only vol-scaled momentum produced evaluated candidates (T2 IC
0.01413 3/7 folds; T3 IC 0.01859, net +447.44%, 4/7 folds — best of
campaign, still below incumbent+0.005 and the trial-adjusted 0.033
floor; T7 degenerate, IC None). Incumbent `mom12_1` re-evaluated IC
0.01785 / +417.42% / 5-of-7 (matches #276); **no replacement**. Six
of nine trials died generation-side: 2× Hermes emitting
`idx.__index__()` (AST dunder allowlist), 3× Hermes exiting 0 without
writing the artifact, 1× host loopback-relay startup failure. The
loop's conservative 5-call failure charge burned the call budget on
failures (37 charged vs 16 observed). Reversal/low-vol/liquidity
families are untested, not falsified (closes-only candidate
interface also bars direct dollar-volume conditioning).

Learning for any successor campaign (new preregistration required):
show validator-forbidden constructs in the generation prompt, retry
artifact-missing inside the trial's call cap, harden relay startup.
This rejects nothing about the loop or the untested families; it
rejects this campaign's candidates at their registered definitions
on this viewed, survivorship-biased window. Reopen trigger: new
preregistration addressing the generator-reliability items above.

## NR-2026-12-11-13 — Autoresearch campaign 2: no keep; generator fixed, relay infra stops campaign at 4 trials (2026-12-11)

Evidence: `../evidence/autoresearch-campaign2-2026-12-11.md` (+ same-name
JSON). Preregistered before any trial (commit `409e434`), successor to
campaign 1 under the #317-fixed generator, keep criteria identical
(adjusted IC ≥ 0.03 + 0.001×trial, ≥ incumbent + 0.005, net > EW,
folds ≥ 4/7), incumbent `mom12_1` seed. Interface investigation
recorded closes-only candidates (`score(series, calendar, idx)` over
closes; provider `volume.day.bin` never loaded/passed), so
liquidity-conditioned momentum was declared untestable-by-interface
and excluded rather than faked with a closes proxy. One bounded run
via the #303 isolated-netns relay pattern: 4 trials, 0 keeps, loop
calls 9 / observed upstream 9, wall 486 s, $0 on
`muse-ember-1.1:free`, promoted=false, registry factor/experiment
0→4, promotion 0→0.

Generator reliability is fixed in this run: valid-generation rate
4/4 and evaluated rate 4/4 (campaign 1: 3/9 evaluated), zero
prompt/contract/model failures under the preregistered taxonomy,
4 distinct hypotheses. All four candidates discarded on the IC legs:
standalone 1–5d reversal T0 IC 0.02088 (best of campaign, above
incumbent by +0.00302 < the +0.005 min-delta; net/folds legs passed),
T2 0.01465, T3 0.01477; T3-lineage vol-scaled-momentum refinement T1
0.01413 / 3-of-7 folds, worse than campaign-1 T3 (0.01859).
Incumbent `mom12_1` re-evaluated IC 0.01785 / +417.42% / 5-of-7,
unchanged; no replacement.

The campaign then stopped on the preregistered infrastructure stop
(`infrastructure_failed`): at the trial-4 generation the host
loopback relay never published its UDS across 3×15 s bounded retries
(relay log empty — it fails silently), consuming no trial and no
call budget, with 9/40 calls and 486/1800 s unused. Standalone
low-volatility therefore remains untested (tilt components only);
liquidity remains untestable-by-interface. This rejects these
reversal/refinement definitions at the gate on this viewed,
survivorship-biased window, and identifies relay-startup
diagnosability as the binding infra item — not the generator.
Reopen trigger: new preregistration with hardened/diagnosable relay
startup; do not weaken the keep criteria to accommodate either
result.

## NR-2026-12-13-14 — Autoresearch campaign 3: Arm A frozen v2 specs rejected at gate; Arm B blocked by retired free upstream slug (2026-12-13)

Evidence: `../evidence/autoresearch-campaign3-2026-12-13.md` (+
same-name JSON). Preregistered before any trial (commit `c5cb770`),
dual-arm matched comparison on the v2 FeatureFrame contract with
identical gates both arms (adjusted IC ≥ 0.03 + 0.001×trial,
≥ incumbent `mom12_1` + 0.005, net > EW, folds ≥ 4/7; dev 2016–2022,
2023+ sealed). One bounded run (head `1e518dd`, total wall 404.6 s,
$0, promoted=false, registry factor/experiment 0→14, promotion 0→0;
per-trial records in registry/JSONL only, this single campaign-level
entry per preregistration):

- **Arm A (deterministic, 6 frozen specs, 6/6 evaluated, 0 keeps):**
  standalone low-volatility IC −0.01026; liquidity-conditioned
  mom63-5 (×0.25 bottom tercile) 0.00222; tercile ladder 0.00387;
  mom63-5 × liquidity rank 0.00024; mom12_1/vol 0.01584 (best;
  net/folds legs pass, both IC legs fail vs 0.0340 adjusted floor and
  incumbent+0.005=0.02285); mom63-5/vol 0.00596. Incumbent re-evaluated
  IC 0.01785 / +417.42% / 5-of-7, unchanged. **All six specs REJECTED
  FOR PROMOTION at their registered definitions** on this viewed,
  survivorship-biased window; only mom12_1/vol has positive IC in
  every regime split (≤2019/2020/≥2021), and it still dilutes IC
  below the incumbent it scales.
- **Arm B (Hermes v2, 8 trials, 0 evaluated):** the #332-hardened
  isolated relay worked every generation (both relay sides
  listening, netns unshared, proxy ready), but upstream returned
  HTTP 404 on all 8 generations: `openrouter/meta/muse-ember-1.1:free`
  is no longer available for free (paid slug suggested). The
  preregistration pins the muse free tier and $0, so no paid-model
  substitution was made. Loop calls 40/40 at dispatch (8×5 expected),
  observed 16, wall 108.3 s loop. **Arm B is an upstream-availability
  finding, not a model/prompt/signal result** — no candidate was ever
  generated, so Arm B neither passes nor fails any signal gate.

Reopen triggers: Arm A definitions only under a new preregistration
on PIT constituents with forward (post-2025) evidence — do not tune
on this viewed window or weaken the keep criteria. Arm B only under
a new preregistration naming a currently-available $0 model (or an
owner-funded paid budget decision); a silent slug swap inside a
preregistered campaign is not a reopen.

## NR-2026-12-29-15 — Autoresearch campaign 4: Hermes/super-vl generation works end-to-end; 0 keeps at the frozen gates (2026-12-29)

Evidence: `../evidence/autoresearch-campaign4-2026-12-29.md` (+
same-name JSON). Preregistered before any trial (commit `9719043`,
distinct from the runner commit `6b5799b` and from these results);
single Hermes arm on the v2 FeatureFrame contract — the
preregistered reopen of campaign 3 Arm B under the #342 re-pin to
`nvidia/nemotron-3.5-super-vl:free` (verified $0). Identical gates
(adjusted IC ≥ 0.03 + 0.001×trial, ≥ incumbent `mom12_1` + 0.005,
net > EW, folds ≥ 4/7; dev 2016–2022, 2023+ sealed), budgets
trials ≤10 / calls ≤40 dispatch-counted / wall ≤1800 s / $0 hard,
≥20 s pacing, retries 0, priced/404 = typed stop with no
substitution. One bounded run (head `6b5799b`, loop wall 1786.5 s,
$0.0 numeric, promoted=false, registry factor/experiment 0→9,
promotion 0→0; per-trial records in registry/JSONL only, this
single campaign-level entry per preregistration):

- **9 trials, 8 evaluated, 0 keeps.** Valid-generation rate 8/9,
  evaluated rate 8/9, 8 distinct hypotheses/code hashes, taxonomy
  {evaluated: 7, model: 2}. Best IC 0.02508 (T7, vol-scaled mom63-5
  + reversal penalty, top liquidity tercile) passes only the
  incumbent-delta leg (≥0.02285) and fails the adjusted floor
  (0.0370), net (187.71 ≤ EW 281.36), and folds (2/7). T3 alone
  passes net+folds legs (IC 0.00504). T0 scored degenerate
  (`mean_ic=None`); T2 reward-to-vol negative IC (−0.00648);
  T8 crashed on the per-generation wall budget, after which the
  wall reserve stopped the campaign (`generator_exhausted`).
  Incumbent re-evaluated IC 0.01785 / +417.42% / 5-of-7, unchanged.
  **All generated definitions REJECTED FOR PROMOTION at their
  registered forms** on this viewed, survivorship-biased window.
- **Generation path closed:** the hardened isolated relay +
  loopback proxy + bwrap Hermes path delivered 8/9 contract-valid
  generations at $0 with pacing gaps 29.8–65.2 s (≥20 s), no
  priced/404 stop, no substitution. Family adherence is a
  measured limitation: the model sampled only liquidity-conditioned
  (5) and low-volatility/reward-to-vol (3) families; no pure
  volume-interaction or reversal-refinement candidate was
  generated in 8 valid generations.

Reopen triggers: definitions only under a new preregistration on
PIT constituents with forward (post-2025) evidence, and generation
prompts that enforce family coverage if family breadth is the
question — do not tune on this viewed window, do not rerun or
extend campaign 4, and do not weaken the keep criteria to
accommodate either result.

## NR-2026-12-29-16 — Paper-to-code via canonical endpoint: Hermes vol-scaled 21d reversal candidate discarded at gates (2026-12-29)

Evidence: `../evidence/paper-to-code-endpoint-2026-12-29.md`;
machine record `../evidence/paper-to-code-endpoint-2026-12-29.json`.
Preregistered before the Hermes call (evidence header written
08:08:27Z, first dispatch 08:09:40Z): short-term reversal candidate
`score = -(21d return)/(20d realized vol)` on the v2 FeatureFrame
contract (own-words method summary; bibliographic citation only, no
copyrighted text). Real Hermes candidate written through the
canonical local endpoint direct-streaming path (2 dispatches, clean
2-turn, artifact SHA-256 `0116cd6b…d89d`, $0), AST-validated
host-side, executed only in no-network bwrap; spec fidelity vs host
reference exact (36,448 pairs, 0 mismatches). Evaluated under frozen
#276 accounting on dev folds 2016–2022 (363 intervals): pooled rank
IC +0.0065, net +366.27%, 4/7 fold wins vs EW (+281.36%); same-run
mom12_1 incumbent reproduces #276 (+0.0178, +417.42%, 5/7).
Preregistered campaign gates (informative-only): pooled-IC leg
(≥0.030) and incumbent-delta leg (≥+0.005) fail, fold leg passes →
**DISCARD, no promotion** (validation `approved=false` by design;
factor/experiment persisted REJECTED in Research Brain, retrieval
proof all true). Vol-scaling slightly lowered IC vs pure rev21
(+0.0087, #276) on this viewed, survivorship-biased window. Failure
attribution: no transport/adapter/model/sandbox failure on any leg;
sole attribution is `gate`. This rejects the candidate at its
registered definition, not the paper→code workflow, which is now
proven end-to-end through the canonical endpoint (first real coding
task on that path; NR-2026-12-11-11 used the LiteLLM proxy).
Reopen trigger: new preregistration on PIT constituents with forward
(post-2025) evidence — not tuning on this viewed window.

## NR-2026-12-29-17 — Autoresearch campaign 5: sticky-Qlib formally REJECTED at the frozen gates (2026-12-29)

Evidence: `../evidence/autoresearch-campaign5-2026-12-29.md` (+
same-name JSON). Preregistered before any trial (commit `96a70c8`,
distinct from the runner/results commit); single trial (trial_index
0) of the frozen #377 sticky rule verbatim (K=20, retain held names
ranked ≤30, fill only from the current Top-20) through the frozen
campaign gates (adjusted IC ≥ 0.03 + 0.001×trial = 0.030 at trial 0,
IC ≥ incumbent `mom12_1` + 0.005, net > EW, folds ≥ 4/7; dev
2016–2022, 2023+ sealed, survivorship HIGH). Signals regenerated via
the identical #375/#377 path; same-run non-sticky control reproduces
#375 IC exactly (0.021544954659850776), and sticky/control IC
equality held — harness sanity clean, no infra failure. One bounded
run (52.3 s CPU-only serial, $0, calls_used 0, promoted=false;
factor+experiment persisted REJECTED in the Research Brain,
retrieval confirmed, promotion count unchanged):

- **Verdict DISCARD — 2 of 4 gate legs pass.** IC legs fail:
  pooled IC +0.02154 < 0.030 floor and ΔIC vs incumbent +0.00370 <
  +0.005. Net (+464.04% > EW +281.36%) and folds (4/7) legs pass.
  This is the preregistered expected outcome, stated before the
  run: campaign 5 exists to close #377 formally, not to tune it —
  no sweep was run and none is authorised by this result.
- **Sticky rule REJECTED FOR PROMOTION at its registered form** on
  this viewed window. The net leg it fixes (vs #375's non-sticky
  +354.61%) does not compensate for two failed IC legs; turnover
  (170.85 vs incumbent 42.10) and drawdown (−50.35%) remain far
  above the incumbent.

Reopen triggers: a new preregistration on PIT constituents with
forward (post-2025) evidence — not tuning on this viewed window,
not rerunning or extending campaign 5, and not weakening the keep
criteria to accommodate the net leg.
