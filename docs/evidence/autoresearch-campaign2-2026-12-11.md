# Autoresearch Campaign 2 — Evidence (2026-12-11)

Machine record: `autoresearch-campaign2-2026-12-11.json` (same dir).
Preregistration (committed before any trial):
`docs/plans/autoresearch-campaign2-preregistration-2026-12-11.md`
(commit `409e434`; runner verified it in HEAD before executing,
`preregistration_in_head_before_trials=true`, head at run start
`409e434d8613…`).

Outcome: **4 trials, 0 keeps, incumbent unchanged; campaign stopped
early by the preregistered infrastructure stop.** Exploratory-dev
only; nothing promoted (`promoted=false` on every record and the
campaign result; registry promotion count 0 before and after).

## Step 1 outcome (interface investigation, recorded in the preregistration)

`score(series, calendar, idx)` receives **closes only** for one symbol
(`BarsData` carries `calendar`/`opens`/`closes`; the candidate sandbox
child is fed `closes` only). The provider stores `volume.day.bin` per
symbol, but the harness never loads it into `BarsData` or passes it to
candidates, so dollar volume (`close × volume`) is **not computable
in-interface**. Liquidity-conditioned momentum was therefore declared
**untestable-by-interface** in the preregistration, excluded from the
families, and no closes-only proxy was relabelled as dollar volume.

## Campaign totals vs preregistered budgets

| Budget | Cap | Actual | OK |
|---|---|---|---|
| Trials | ≤ 12 | 4 | yes (stopped early, see below) |
| Upstream calls (loop accounting) | ≤ 40 | 9 | yes |
| Upstream calls (observed at proxy) | ≤ 40 | 9 | yes |
| Wall | ≤ 1800 s | 486.1 s | yes |
| Spend | $0 | $0 (see below) | yes |

Stop reason: `infrastructure_failed`. At the trial-4 generation the
host loopback relay failed to publish its UDS after the bounded
startup retry (3 attempts × 15 s, #317 hardening); Hermes never
launched, so per the typed #317 semantics this consumed **no trial
and no call budget** — it is a campaign-stop event, not a crashed
trial. The trial-04 relay log is empty (the relay produced no output
before failing to publish), so the root cause beyond
`loopback_relay_host_failed:uds_not_ready` is not recorded by the
relay itself. Budgets were not exhausted (9/40 calls, 486/1800 s);
the campaign ended because a preregistered stop condition fired, not
because the trial/call/wall budgets bound.

Per-trial observed proxy posts: T0 2, T1 2, T2 3, T3 2 (total 9;
loop accounting identical at 9 because no generation failed). The
per-generation hard kill (5 observed posts) never fired. A first
launch attempt died at import time (system `python3` lacks the
project's `pydantic`) before the env gate — no trials, no calls, no
spend; the executed run used the project venv interpreter.

Spend: the only upstream configured anywhere in the run is the free
variant `openrouter/meta/muse-ember-1.1:free` behind the loopback
alias `hermes-smoke-free`. Every completed generation recorded
`estimated_cost_usd = 0.0` (numeric sum $0.0; `cost_status=unknown`
from the free upstream). No paid model was reachable through the
proxy config.

## Preregistered measurements

| Metric | Campaign 2 | Campaign 1 (reference) |
|---|---|---|
| Valid-generation rate | **4/4 = 1.0000** | 3/9 evaluated |
| Evaluated rate | **4/4 = 1.0000** | **3/9 = 0.3333** |
| Evaluated count > 3 | **yes (4 > 3)** | — |
| Distinct hypotheses (valid generations) | 4 | — |
| Distinct candidate code SHA-256 (excl. crash placeholder) | 4 | — |

Failure taxonomy (frozen mapping from the preregistration, applied by
the runner from recorded exception types/reasons):

| Category | Trials | Notes |
|---|---|---|
| evaluated (signal result, keep legs decide) | 4 | T0–T3 all scored |
| model | 0 | no cap breach, no timeout, no degenerate candidate |
| prompt | 0 | no artifact-missing (campaign 1: 3) |
| contract | 0 | no AST/contract rejection (campaign 1: 2 dunder rejections) |
| infra | 0 trials; 1 campaign-stop | relay UDS startup at trial-4 generation |
| unclassified | 0 | — |

The #317 generator fixes worked on their own terms: with the embedded
validated example, forbidden-patterns list, structured
artifact-missing, and pre-dispatch contract check, every launched
generation produced a contract-valid artifact that was evaluated —
zero prompt/contract failures in 4/4, against campaign 1's 6/9
generation-side failures. The binding constraint moved to host relay
startup reliability, which stopped the campaign after 4 trials
despite bounded retry.

## Sandbox / isolation attestation

For every generation that launched Hermes (T0–T3): bwrap
`--unshare-all` with **no `--share-net`** (`net_unshared=true`),
`--cap-drop ALL`, `--clearenv`; the only socket crossing into the
netns was the proxy UDS published by the host loopback relay
(`uds_relay.via_unix_socket=true`). Candidate code executed only in
the loop's bwrap no-network runner (fail-closed; no subprocess
fallback for live candidates). The real OpenRouter key stayed in the
host proxy process (CredentialResolver LITELLM scope, source name
only in the record); `secret_values_absent_from_records=true`
(post-run scan of the evidence blob).

Declared deviation, as preregistered: generation uses the #303
isolated-relay pattern, not the #304 `HermesHypothesisGenerator`
wiring (which delegates to the demonstrator's share-net launcher and
cannot attest egress denial).

## Data discipline

Provider `/tmp/omp-baselines/artifacts/qlib-universe` verified
fail-closed against the rebuilt manifest before any price read
(632 files). Bars truncated to `window_end=2022-12-31` before reads:
105 symbols, calendar ends 2022-12-30 in the truncated window
(`sealed_2023plus=true`). 2023+ was never read. Survivorship label
carried: 105 present-day tickers, 0 delisted, HIGH residual bias —
relative comparisons only.

## Incumbent

Seed `mom12_1` re-evaluated under the frozen harness:
IC **0.01785**, pooled net **+417.42%**, EW +281.36%, folds **5/7** —
matching campaign 1's re-evaluation and #276's 0.0179. No candidate
passed the keep legs, so the final dev incumbent is still `mom12_1`
(IC 0.01785). **Replaced: none.**

## Per-trial table

Code SHA-256 prefixes; IC = pooled mean rank IC; net = pooled net %
(frozen #276 accounting, 5 bps); folds = wins vs EW of 7.

| Trial | Verdict | Family (as declared by generator) | Code SHA | IC | Net % | Folds | Calls (loop/obs) | Hypothesis |
|---|---|---|---|---|---|---|---|---|
| 0 | discard | short-term reversal (1-5d horizons) | 54dc8c950a… | 0.02088 | +446.05 | 5/7 | 2/2 | Vol-scaled 1-5d reversal; oversold names relative to prior 60d vol bounce |
| 1 | discard | vol-scaled momentum refinement (T3 lineage) | 22e9e8d634… | 0.01413 | +301.59 | 3/7 | 2/2 | Soft-clipped risk-adjusted 12-1 and 6-1 momentum minus vol-scaled 5-day reversal, with a modest low-volatility tilt |
| 2 | discard | short-term reversal (1-5d horizons) | 881d8b852b… | 0.01465 | +451.57 | 4/7 | 3/3 | Vol-scaled tanh-clipped 2/5/10/21d reversal; moderate oversold moves bounce most, extremes capped |
| 3 | discard | short-term reversal (1-5d horizons) | 5b0b65cc9e… | 0.01477 | +439.49 | 4/7 | 2/2 | Vol-scaled, clipped 1-5d reversal bounce amplified when the prior 20d trend ending 5d ago aligns |

Discard reasons (all legs must pass; adjusted IC floor = 0.03 +
0.001×trial_index; keep criteria identical to campaign 1):

- T0: IC 0.02088 < adjusted 0.0300; above the incumbent by only
  +0.00302 < the +0.005 min-delta. (Net +446.05 > EW and folds 5/7
  passed.) Best campaign-2 candidate by IC, and above campaign-1
  T3's 0.01859 — still a discard on both IC legs.
- T1: IC 0.01413 < adjusted 0.0310; < incumbent+0.005; folds 3 < 4.
- T2: IC 0.01465 < adjusted 0.0320; < incumbent+0.005. (Net and
  folds legs passed.)
- T3: IC 0.01477 < adjusted 0.0330; < incumbent+0.005. (Net and
  folds legs passed.)

No trial was a crash or timeout. All four hypotheses are distinct
(distinct summaries and distinct code hashes, measured above).

## Comparison vs manual baselines (#276) and campaign 1

Manual best: `mom12_1` IC 0.0179 / net +417.42% / 5-of-7 (itself FAIL
at the #276 IC gate). Campaign-2 best evaluated candidate (T0):
IC 0.02088 / net +446.05% / 5-of-7 — IC above `mom12_1` by +0.00302,
under the preregistered +0.005 min-delta, so **no dev-incumbent
replacement**. Campaign-1 T3 remains the best vol-scaled-momentum
candidate on record (IC 0.01859); the T3-lineage refinement (T1)
underperformed it (0.01413, folds 3/7).

Family coverage, honestly: standalone short-term reversal (1–5d) is
now tested — three evaluated candidates, IC 0.01465–0.02088, all
below the 0.03 adjusted floor; that rejects these reversal
definitions at the gate, not every reversal variant. Vol-scaled
momentum refinement (T3 lineage) tested once, worse than T3.
Low-volatility as a standalone family remains **untested** (it
appeared only as a tilt inside T1 and as vol-scaling inside the
reversal candidates); the infrastructure stop ended the campaign
before the generator proposed it standalone. Liquidity-conditioned
momentum remains untestable-by-interface (closes-only `score`), as
preregistered.

## Research Brain persistence proof

Registry counts before → after: factor 0→4, experiment 0→4,
validation 0→0 (no keeps, so no validation proposals — consistent),
promotion 0→0. Campaign JSONL: 4 lines = 4 trials
(`jsonl_matches_trials=true`). Every trial above is in both records.
Per the preregistration, discarded trials live in the registry/JSONL
only; the single campaign-level NR entry (NR-2026-12-11-13) records
the reusable learning. The registry database and JSONL live in the
gitignored work dir `var/research-campaign2/` (same persistence
mechanism as campaign 1).

## Reproducibility notes

- Head at run start: `409e434d8613…` (the campaign-2 preregistration
  commit, predating all trials); runner refused unless the
  preregistration is in HEAD and `ADVISORAI_RUN_CAMPAIGN2=1`.
- Upstream: `openrouter/meta/muse-ember-1.1:free` via loopback alias
  `hermes-smoke-free`; observed posts per trial 2/2/3/2; Hermes
  elapsed 64.5 s / 28.0 s / 136.2 s / 108.3 s; estimated costs all 0.0.
- Provider: manifest-verified 632 files, 105 symbols, 3272 calendar
  days truncated to ≤2022-12-31 (max struck date 2022-12-30).
- Seeds: loop seed 12345 (single-seed spec, identical to campaign 1);
  candidate generation is a hosted free-tier model call and is not
  bit-reproducible — the record carries code hashes and full
  generation details so every evaluated candidate is auditable.
- An initial launch with the system interpreter failed at import
  (`pydantic` absent) before any trial; the executed run used the
  project venv. Recorded here so the run is reproducible as-run.

## Learning

Two distinct results, stated separately. (1) Generator reliability:
the #317 prompt/contract fixes eliminated campaign 1's dominant
failure mode in this run (0 prompt/contract/model failures in 4
launched generations; evaluated rate 4/4 vs campaign 1's 3/9). (2)
Signal + infrastructure: standalone 1–5d reversal candidates scored
IC 0.01465–0.02088 — above the incumbent in one case (T0) but below
every keep leg that matters (adjusted floor, +0.005 min-delta) — and
the campaign then stopped on host relay startup (UDS never
published in 3×15 s bounded retries, empty relay log), leaving the
standalone low-volatility family still untested. A successor
campaign needs a new preregistration; hardening relay startup
diagnosability (the relay fails silently) is the concrete infra
item, and no keep criterion is weakened to accommodate either result.
