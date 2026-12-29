# Autoresearch Campaign 4 — Evidence (2026-12-29 preregistration, executed 2026-12-29)

Machine record: `autoresearch-campaign4-2026-12-29.json` (same dir).
Preregistration (distinct commit before the runner and any trial):
`docs/plans/autoresearch-campaign4-preregistration-2026-12-29.md`
(commit `9719043`; runner commit `6b5799b`; runner verified the
preregistration in HEAD before executing,
`preregistration_in_head_before_trials=true`, head at run start
`6b5799b…`). Executed **once** (evidence-exists guard in the
runner); termination is final — no rerun, no extension.

Outcome: **9 trials attempted, 8 evaluated, 0 keeps; incumbent
unchanged; nothing promoted** (`promoted=false` everywhere;
registry promotion count 0 before and after). Exploratory-dev
only. Unlike campaign 3 Arm B, the generation path worked
end-to-end: the binding constraint is again the signal gates, not
upstream availability.

## Campaign totals vs preregistered budgets

| Budget | Cap | Actual | OK |
|---|---|---|---|
| Trials | ≤ 10 | 9 | yes |
| Calls (loop, count-at-dispatch, 4/generation) | ≤ 40 | 24 | yes |
| Calls (observed at proxy) | ≤ 40 | 22 (per-trial 2,2,2,3,3,2,3,3,2) | yes |
| Wall (loop) | ≤ 1800 s | 1786.5 s loop; 2049.6 s total run incl. regime re-evaluation | yes |
| Spend | $0 hard | $0.0 (numeric sum over 8 completed generations; `cost_status=unknown` from the free upstream) | yes |
| Pacing | ≥ 20 s between generations | gaps (prev generation end → next dispatch) 29.8–65.2 s, compliant; no pacing sleep was ever needed because candidate evaluation plus generation latency already exceeded 20 s | yes |
| Retries | 0 | Hermes `api_max_retries: 0`, proxy `num_retries: 0`; observed 2–3 posts/generation are Hermes turns, no retry inflation | yes |

Stop reason: `generator_exhausted`. Trial 8's generation was
hard-killed at its per-generation wall budget
(`hermes_wall_time_budget_exceeded`, crash trial); at the next
dispatch the remaining wall reserve was <30 s, so the generator
raised `GeneratorExhausted` and the loop stopped at 9 trials with
calls and trials inside budget. No upstream priced/unavailable
stop fired (`upstream_stops=[]`): every completed generation
recorded `estimated_cost_usd = 0.0`, `completed=true`, Hermes exit
0. The single proxy alias `hermes-smoke-free` →
`openrouter/nvidia/nemotron-3.5-super-vl:free` was the only
upstream reachable; no substitution occurred or was needed.

Incumbent `mom12_1` re-evaluated under the frozen harness:
IC **0.01785**, pooled net **+417.42%**, EW +281.36%, folds **5/7**
— identical to campaigns 1–3. **Replaced: none.**

## Per-trial results (identical frozen gates)

Adjusted IC floor = 0.03 + 0.001×trial; incumbent+0.005 = 0.02285;
net must beat EW +281.36%; folds ≥ 4/7. Code SHA-256 prefixes;
full hashes, prompts hashes, per-fold metrics, and generation
details are in the JSON.

| Trial | Verdict | Family (as generated) | Code SHA… | IC | Net % | Folds | Turn. | Max DD % |
|---|---|---|---|---|---|---|---|---|
| 0 | discard | liquidity-conditioned momentum | dc693766… | None (degenerate) | 0.00 | 1/7 | 0.0 | 0.0 |
| 1 | discard | liquidity-conditioned momentum | 32c13617… | 0.02081 | +175.02 | 1/7 | 102.2 | −34.39 |
| 2 | discard | low-volatility (reward-to-vol) | 61581a74… | −0.00648 | +234.72 | 3/7 | 140.6 | −25.57 |
| 3 | discard | liquidity-conditioned momentum | f2b74362… | 0.00504 | +323.39 | 4/7 | 89.5 | −29.67 |
| 4 | discard | liquidity-conditioned momentum | b2df6014… | 0.00494 | +274.70 | 3/7 | 88.8 | −27.48 |
| 5 | discard | liquidity-conditioned momentum | 146c3bd1… | 0.02088 | +172.03 | 2/7 | 102.1 | −34.94 |
| 6 | discard | low-volatility (reward-to-vol) | d02e7327… | 0.00494 | +274.70 | 3/7 | 88.8 | −27.48 |
| 7 | discard | low-volatility (reward-to-vol) | 176ec19f… | **0.02508** | +187.71 | 2/7 | 71.5 | −33.92 |
| 8 | crash | generator_error (wall) | — | — | — | — | — | — |

Discard reasons are leg-driven from the frozen `decide_verdict`:

- **T7 (best IC 0.02508)** is the only candidate passing the
  incumbent+0.005 IC leg (0.02508 ≥ 0.02285), but fails the
  trial-adjusted floor (0.0370), the net leg (187.71 ≤ EW 281.36),
  and folds (2/7). Its hypothesis adds a short-term reversal
  penalty to vol-scaled mom63-5 restricted to the top liquidity
  tercile.
- **T3** is the only candidate passing net (323.39 > 281.36) and
  folds (4/7) legs, but IC 0.00504 fails both IC legs by a wide
  margin.
- **T1/T5** (vol-scaled mom63-5, liquidity-conditioned) reach
  IC ≈ 0.0208–0.0209 — T5's 0.02088 is numerically the campaign-2
  T0 value to 5 digits — but fail the adjusted floor, the
  incumbent-delta leg (both < 0.02285), net, and folds.
- **T0** is a contract-valid generation (`status=completed`,
  2 observed posts, Hermes exit 0) whose candidate scored
  degenerately: metrics present but `mean_ic=None`, net 0.0,
  turnover 0.0 (taxonomy `model`). It fails closed on every leg,
  including `incumbent_ic_missing` in its reason list.
- **T2** (21-day reward-to-vol) is negative IC (−0.00648):
  standalone low-volatility/reward-to-vol as generated here does
  not carry.
- **T4 and T6** record identical metrics (IC 0.00494, net
  +274.70, folds 3/7, turnover 88.75) from distinct code hashes —
  rank-equivalent vol-scaled mom63-5 formulations.
- **T8** crashed on the per-generation wall budget (Hermes killed
  at 173.6 s near the campaign deadline; taxonomy `model`).

Family sampling (generation behavior, recorded honestly): the
generator sampled liquidity-conditioned momentum 5 times and
low-volatility/reward-to-vol 3 times across the 8 valid
generations; no pure volume-interaction or reversal-refinement
candidate was generated (T7 embeds a reversal penalty inside a
low-volatility-family candidate). The prompt listed all four
preregistered families; adherence was the model's choice.

Regime splits (frozen `evaluate_scores` on the identical score
matrix; full tables in the JSON `reevaluation_and_regimes`;
cross-check re-evaluation matches recorded ICs to <1e-9 for every
trial with a non-None recorded IC, trials 1–7; T0 is degenerate on
both paths). IC by regime — T7 is front-loaded (≤2019: 0.03723,
2020: 0.01470, ≥2021: 0.00299); T1/T5 are positive in all three
regimes but never reach the gate; T2/T3 flip sign across regimes.

Measurement: valid-generation rate **8/9 = 0.8889**; evaluated rate
**8/9** (T0's degenerate metrics count as evaluated, T8 crash
does not); distinct hypotheses 8; distinct code hashes 8
(excluding the crash placeholder); failure taxonomy
{evaluated: 7, model: 2} (T0 degenerate + T8 wall); mean turnover
85.41; worst drawdown −34.94%.

## Gates, data, and sandbox attestation

One `CampaignSpec` (`campaign4-2026-12-29`): IC floor
0.03 + 0.001×trial, incumbent mom12_1 + 0.005, pooled net > EW,
folds ≥ 4/7, dev 2016–2022, `window_end=2022-12-31`, top_k 20,
5 bps frozen harness. Provider manifest verified fail-closed
before any price read (632 files,
sha256 `0523650c62ce8fdd7616341a301c026308f53a045739b425f16ebb10d08d90bd`);
bars truncated to ≤2022-12-31 (105 symbols, calendar ends
2022-12-30, `sealed_2023plus=true`); 2023+ never read.
Survivorship label carried: 105 present-day tickers, relative
comparisons only.

Generation: Hermes in bwrap `--unshare-all` (no `--share-net`,
`net_unshared=true` on all 9 generation details) → host UDS relay
(#332 startup hardening + #343 connect-timeout fix) → host
loopback LiteLLM proxy → `openrouter/nvidia/nemotron-3.5-super-vl:free`.
Hermes config pins `model.max_tokens=8192` and
`api_max_retries: 0`. The real key was resolved by name via
`CredentialResolver` (LITELLM scope; source name
`OPENROUTER_API_KEY` recorded, value never) into the proxy process
only; the sandbox received a synthetic key.
`secret_values_absent_from_records=true`. Candidate evaluation ran
only in the loop's v2 bwrap no-network runner (fail-closed); the
spawn path was used solely for regime re-evaluation.

## Research Brain persistence proof

Registry counts before → after: factor/experiment 0→9,
validation 0→0, promotion 0→0. Campaign JSONL: 9 lines = 9 trials
(`jsonl_matches_trials=true`). Registry/JSONL live in the
gitignored work dir `var/research-campaign4/`. Per the
preregistration, discarded/failed trials live in registry/JSONL
only; the single campaign-level NR entry is NR-2026-12-29-15.

## Reproducibility notes

- Head at run start `6b5799b…` (runner commit; preregistration
  `9719043` in ancestry, verified in HEAD by the runner before
  trials). Env gate `ADVISORAI_RUN_CAMPAIGN4=1`; invoked CPU-only
  (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`,
  `nice -n 15`), serial. Started 2026-12-29T03:41:38Z, finished
  04:15:48Z; loop wall 1786.5 s, total 2049.6 s.
- Provider: `/home/maaro/omp-campaign3-data/qlib-universe`,
  manifest-verified 632 files, 105/105 symbols with volume (same
  snapshot as campaign 3).
- Upstream: `openrouter/nvidia/nemotron-3.5-super-vl:free` via
  loopback alias `hermes-smoke-free`; observed posts 22 total;
  loop dispatch accounting 24/40; $0.
- Generation is a hosted free-tier model call and is not
  bit-reproducible; per-trial prompt SHA-256, code hashes,
  pacing gaps, and observed posts are recorded in the JSON.

## Learning

(1) Infra: the super-vl generation path works end-to-end through
the hardened isolated relay — 8/9 valid generations, $0, pacing
compliant, bwrap evaluation clean. Upstream slug availability,
campaign 3 Arm B's finding, is closed for this pin. (2) Signal:
LLM-generated liquidity-conditioned and vol-scaled candidates
converge on the same family the deterministic campaign-3 Arm A
specs tested, and none passes the frozen gates; the best
(0.02508) clears only the incumbent-delta leg. (3) Generation
behavior: the model sampled only two of the four preregistered
families in 8 valid generations — family adherence is itself a
measured limitation. Reopening any of these definitions requires
a new preregistration (forward evidence / PIT constituents);
the gates are not weakened to accommodate this result.
