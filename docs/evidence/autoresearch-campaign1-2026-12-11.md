# Autoresearch Campaign 1 — Evidence (2026-12-11)

Machine record: `autoresearch-campaign1-2026-12-11.json` (same dir).
Preregistration (committed before any trial):
`docs/plans/autoresearch-campaign1-preregistration-2026-12-11.md`
(commit `21658a0`; runner verified it in HEAD before executing,
`preregistration_in_head_before_trials=true`, head at run start
`21658a06e8ad…`).

Outcome: **9 trials, 0 keeps, incumbent unchanged.** Exploratory-dev
only; nothing promoted (`promoted=false` on every record and the
campaign result; registry promotion count 0 before and after).

## Campaign totals vs preregistered budgets

| Budget | Cap | Actual | OK |
|---|---|---|---|
| Trials | ≤ 12 | 9 | yes |
| Upstream calls (loop accounting) | ≤ 40 | 37 | yes |
| Upstream calls (observed at proxy) | ≤ 40 | 16 | yes |
| Wall | ≤ 1800 s | 1326.0 s | yes |
| Spend | $0 | $0 (see below) | yes |

Stop reason: `call_budget` (loop accounting). Reconciliation, stated
plainly: the #304 loop charges the per-generation expected cap (5)
for every generator-side failure, so loop calls (37) exceed observed
proxy posts (16). Both accountings are within the 40 cap; the loop
stopped the campaign on its conservative charge after trial 8.
Per-trial observed posts: T0 3, T1 2, T2 2, T3 3, T4 0, T5 1, T6 3,
T7 2, T8 0 (trial 8 failed at relay startup — its proxy log records
0 completions; Hermes never launched). Per-generation hard kill was
armed at 5 observed posts and never fired.

Spend: the only upstream configured anywhere in the run is the free
variant `openrouter/meta/muse-ember-1.1:free` behind the loopback
alias `hermes-smoke-free`. Every completed generation that reported
pricing recorded `estimated_cost_usd = 0.0` (numeric sum $0.0;
`cost_status=unknown` from the free upstream). No paid model was
reachable through the proxy config.

## Sandbox / isolation attestation

For every generation that launched Hermes (T0–T7): bwrap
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
matching #276's recorded 0.0179 (rebuilt-provider drift negligible).
No candidate passed the keep legs, so the final dev incumbent is
still `mom12_1` (IC 0.01785). **Replaced: none.**

## Per-trial table

Code SHA-256 prefixes; IC = pooled mean rank IC; net = pooled net %
(frozen #276 accounting, 5 bps); folds = wins vs EW of 7.

| Trial | Verdict | Family (as declared by generator) | Code SHA | IC | Net % | Folds | Calls (loop/obs) | Hypothesis / failure |
|---|---|---|---|---|---|---|---|---|
| 0 | crash | generator_error | 0cfdd78ab2… | — | — | — | 5/3 | Hermes code rejected by AST allowlist: `idx.__index__()` (dunder forbidden) |
| 1 | crash | generator_error | 0cfdd78ab2… | — | — | — | 5/2 | Same dunder rejection |
| 2 | discard | vol-scaled momentum horizons | c006e774b5… | 0.01413 | +306.34 | 3/7 | 2/2 | Vol-scaled multi-horizon momentum skipping the most recent week |
| 3 | discard | vol-scaled momentum horizons | d87a6b7e3d… | 0.01859 | +447.44 | 4/7 | 3/3 | Vol-scaled smoothed 12-to-3-month momentum skipping latest month + short-term reversal blend |
| 4 | crash | generator_error | 0cfdd78ab2… | — | — | — | 5/0 | Artifact missing: Hermes exit 0, usage `completed=false`, no candidate.py written |
| 5 | crash | generator_error | 0cfdd78ab2… | — | — | — | 5/1 | Artifact missing (as T4) |
| 6 | crash | generator_error | 0cfdd78ab2… | — | — | — | 5/3 | Artifact missing (as T4) |
| 7 | discard | vol-scaled momentum horizons | 8dc73f81ba… | — (None) | 0.00 | 1/7 | 2/2 | Vol-scaled multi-horizon smoothed momentum + small reversal blend; produced no usable IC (degenerate scores) |
| 8 | crash | generator_error | 0cfdd78ab2… | — | — | — | 5/0 | Host loopback relay failed to publish UDS (`uds_not_ready`); Hermes never launched |

Crash code SHA `0cfdd78ab2…` is the loop's fixed placeholder for
generator failures (`# generator failed`), not candidate code.

Discard reasons (all legs must pass; adjusted IC floor = 0.03 +
0.001×trial_index):

- T2: IC 0.01413 < adjusted 0.0320; < incumbent+0.005 (0.0229);
  folds 3 < 4. (Net leg passed: +306.34 > EW +281.36.)
- T3: IC 0.01859 < adjusted 0.0330; < incumbent+0.005 (0.0229).
  (Net +447.44 > EW and folds 4/7 passed.) Best campaign candidate —
  still a discard.
- T7: IC None; net 0.00 not > EW; folds 1 < 4.

## Comparison vs manual baselines (#276)

Manual best: `mom12_1` IC 0.0179 / net +417.42% / 5-of-7 (itself FAIL
at the #276 IC gate). Campaign best **evaluated** candidate (T3):
IC 0.01859 / net +447.44% / 4-of-7 — IC marginally above mom12_1
(+0.0007, far under the +0.005 min-delta), weaker folds. **No
campaign candidate beats the manual best under the preregistered
keep criteria; there is no dev-incumbent replacement.** The
vol-scaling direction repeated its demonstrator result (NR-11):
IC at or below plain 12-1 momentum's neighborhood, never near the
0.03 floor.

Family coverage, honestly: only vol-scaled momentum produced
evaluated candidates. Short-term reversal appeared only as a blend
component (T3, T7); low-vol and liquidity-conditioned momentum
produced no evaluated candidate (generator failures intervened; the
closes-only interface also bars direct dollar-volume conditioning,
as declared in the preregistration). Coverage of the remaining
families is untested, not falsified.

## Research Brain persistence proof

Registry counts before → after: factor 0→9, experiment 0→9,
validation 0→0 (no keeps, so no validation proposals — consistent),
promotion 0→0. Campaign JSONL: 9 lines = 9 trials
(`jsonl_matches_trials=true`). Every trial above, crashes included,
is in both records. Per the preregistration, discarded trials live
in the registry/JSONL only; the single campaign-level NR entry
(NR-2026-12-11-12) records the reusable learning.

## Learning

Generator reliability, not signal search, was the binding
constraint: 6 of 9 trials died generation-side (2× dunder-"fix"
idiom rejected by the AST allowlist, 3× Hermes ending cleanly
without writing the artifact, 1× host relay startup failure). The
loop's conservative failure charge (5 calls/trial) burned the call
budget on failures — 37 loop calls for 16 observed. A future
campaign should (a) show the validator's forbidden constructs in
the prompt, (b) treat artifact-missing as a bounded retry within
the same trial's call cap, and (c) harden relay startup — all under
a new preregistration, not by tuning this one.
