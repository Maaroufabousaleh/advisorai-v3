# Autoresearch Campaign 3 — Evidence (2026-12-13 preregistration, executed 2026-12-28)

Machine record: `autoresearch-campaign3-2026-12-13.json` (same dir).
Preregistration (committed before any trial):
`docs/plans/autoresearch-campaign3-preregistration-2026-12-13.md`
(commit `c5cb770`, in HEAD ancestry; runner verified it in HEAD before
executing, `preregistration_in_head_before_trials=true`, head at run
start `1e518dd…` — the merge of current main plus the bwrap
uv-interpreter fix that greens CI).

Outcome: **Arm A 6 trials evaluated, 0 keeps; Arm B 8 trials, 0
evaluated (upstream blocker, below), 0 keeps; incumbent unchanged.**
Dual-arm comparison is therefore conclusive for Arm A only: Arm B
produced no scored candidate, so no A-vs-B signal comparison exists.
Exploratory-dev only; nothing promoted (`promoted=false` everywhere;
registry promotion count 0 before and after).

## Campaign totals vs preregistered budgets

| Budget | Cap | Arm A actual | Arm B actual | OK |
|---|---|---|---|---|
| Trials | A ≤ 6 / B ≤ 12 | 6 | 8 (stopped, see below) | yes |
| Calls (loop, counted at dispatch) | B ≤ 40 | 0 (deterministic) | 40 (8 × 5 expected/generation) | yes (= cap) |
| Calls (observed at proxy) | B ≤ 40 | 0 | 16 (2 per generation) | yes |
| Wall | ≤ 1800 s per arm | 210.1 s loop | 108.3 s loop; 404.6 s total run | yes |
| Spend | $0 | $0 | $0 (no completed upstream call; see below) | yes |

Stop reasons: Arm A `trial_budget` (all 6 frozen specs run). Arm B
`call_budget`: the loop counts 5 expected calls per generation at
dispatch, so 8 generations exhaust the 40 cap before trial 9 despite
only 16 observed proxy posts.

## Arm A — deterministic frozen specs (v2 FeatureFrame, bwrap eval)

Six preregistered specs verbatim, zero LLM calls, evaluated in the v2
bwrap no-network runner. Cross-check re-evaluation (spawn path,
identical score matrix) matches every recorded IC to <1e-9
(`reeval_matches_recorded=true` for all 6).

Incumbent `mom12_1` re-evaluated under the frozen harness:
IC **0.01785**, pooled net **+417.42%**, EW +281.36%, folds **5/7** —
matching campaigns 1–2. No candidate passed the keep legs, so the
final dev incumbent is still `mom12_1`. **Replaced: none.**

| Trial | Verdict | Family | Code SHA-256… | IC | Net % | Folds | Turn. | Max DD % |
|---|---|---|---|---|---|---|---|---|
| 0 | discard | low-volatility (−realized_vol_20) | 79371237… | −0.01026 | +145.09 | 1/7 | 74.05 | −22.35 |
| 1 | discard | liquidity-conditioned mom63-5 (×0.25 bottom tercile) | e090bcbe… | 0.00222 | +229.29 | 2/7 | 80.30 | −36.79 |
| 2 | discard | liquidity-conditioned mom63-5 (tercile ladder) | 7a8e230d… | 0.00387 | +260.78 | 2/7 | 78.40 | −35.26 |
| 3 | discard | volume-momentum (mom63-5 × liquidity rank) | 0228ab93… | 0.00024 | +234.32 | 3/7 | 74.75 | −38.41 |
| 4 | discard | vol-scaled mom12_1 / realized_vol_20 | dd57de36… | **0.01584** | +398.39 | 4/7 | 62.70 | −29.30 |
| 5 | discard | vol-scaled mom63-5 / realized_vol_20 | ffc6d7fa… | 0.00596 | +329.13 | 3/7 | 86.75 | −29.63 |

Discard reasons are leg-driven, not crashes (adjusted IC floor =
0.03 + 0.001×trial; incumbent+0.005 = 0.02285; net must beat EW
+281.36%; folds ≥ 4/7):

- T0–T3 fail all four legs. T0 standalone low-volatility now tested
  standalone on the v2 contract: IC −0.01026 — rejected as defined.
- T4 (best Arm A, mom12_1/vol) passes the net and folds legs but
  fails both IC legs (0.01584 < 0.0340 adjusted; < incumbent+0.005).
  Vol-scaling the incumbent helps stability (4/7 folds, lowest
  turnover) but dilutes IC below the incumbent itself.
- T5 fails both IC legs and folds (net leg passes).

Regime splits (frozen `evaluate_scores` on the identical score
matrix; full per-trial tables in the JSON `reevaluation_and_regimes`).
IC by regime — T4 is the only spec with positive IC in all three
regimes (≤2019: 0.01714, 2020: 0.01557, ≥2021: 0.01584); every other
spec flips sign across regimes (e.g. T1/T2/T3/T5 positive in 2020,
negative ≥2021). Arm A measurement: evaluated 6/6, distinct
hypotheses 6, distinct code hashes 6, taxonomy {evaluated: 6},
mean turnover 76.16, worst drawdown −38.41%.

## Arm B — Hermes v2: executed, blocked upstream (precise)

Arm B ran the preregistered generator exactly as specified: host
LiteLLM proxy → host UDS relay (#332-hardened startup) → bwrap
`--unshare-all` (no `--share-net`, cap-drop ALL, clearenv) →
in-sandbox relay shim → Hermes (`muse-ember-1.1:free` alias), per-
generation cap 5 observed posts / 300 s. **The relay and isolation
worked on every generation** (host and sandbox relay both listening;
`net_unshared=true`; proxy ready): Hermes reached the proxy, and the
proxy reached OpenRouter. The failure is upstream of generation:

```
API call failed after 1 retries: HTTP 404: litellm.NotFoundError:
OpenrouterException - This model is unavailable for free. The paid
version is available now - use this slug instead: meta/muse-ember-1.1
```

Identical on all 8 generations (Hermes exit 0 after the failed API
call, 5.0–8.5 s each; usage `failed=true, completed=false`; no
candidate artifact written). The free slug
`openrouter/meta/muse-ember-1.1:free` has been retired upstream.
The preregistration pins this muse free-tier model and $0 spend, so
the paid slug was **not** substituted — that would breach both the
preregistration and the budget. No paid model was reachable through
the proxy config; no completed call, no cost recorded
(`estimated_cost_usd` null on all 8; numeric sum null).

Per-trial accounting (all 8 identical in kind): verdict crash
(generator_error), taxonomy `prompt` (frozen mapping:
ArtifactMissingError → prompt; the recorded root cause here is
upstream availability, not prompt quality — no model output exists
to judge), observed proxy posts 2, loop dispatch charge 5.

Arm B measurement: trials 8, evaluated **0/8**, valid generations
0/8, keeps 0, best IC null. **Arm B therefore measures nothing
about the model or the v2 prompt; it measures upstream slug
availability.** Reopening Arm B requires a new preregistration
naming a currently-available $0 model (or an owner decision to fund
the paid slug under a new budget) — not a silent slug swap, and not
a weakened gate.

## Gates (identical both arms, by construction)

One `_spec()` factory in the runner: IC floor 0.03 + 0.001×trial,
incumbent mom12_1 + 0.005, pooled net > EW, folds ≥ 4/7, dev
2016–2022, `window_end=2022-12-31`, top_k 20, 5 bps frozen harness.
Same re-evaluated incumbent passed to both arms. Sealed window:
provider manifest verified fail-closed before any price read
(632 files, sha256 in JSON); bars truncated to ≤2022-12-31
(105 symbols, calendar ends 2022-12-30, `sealed_2023plus=true`);
2023+ never read. Survivorship label carried from campaigns 1–2:
105 present-day tickers, relative comparisons only.

## Research Brain persistence proof

Registry counts before → after Arm A → after Arm B:
factor/experiment 0→6→14, validation 0→0→0, promotion 0→0→0.
Campaign JSONL: Arm A 6 lines = 6 trials; Arm B 8 lines = 8 trials
(`jsonl_matches_trials=true` both arms). Registry/JSONL live in the
gitignored work dir `var/research-campaign3/`. Per the
preregistration, discarded/failed trials live in registry/JSONL
only; the single campaign-level NR entry is NR-2026-12-13-14.
`secret_values_absent_from_records=true` (post-run scan of the
evidence blob; the real key stayed in the host proxy process under
CredentialResolver LITELLM scope — source name only in the record).

## Reproducibility notes

- Head at run start `1e518dd…` (merge of main #339/#336/#335 +
  bwrap uv-interpreter fix; prereg `c5cb770` in ancestry, verified
  in HEAD by the runner before trials). Env gate
  `ADVISORAI_RUN_CAMPAIGN3=1`; executed 2026-12-28, total wall
  404.6 s.
- Provider: `/home/maaro/omp-campaign3-data/qlib-universe`,
  manifest-verified 632 files, 105/105 symbols with volume.
- Arm B upstream (as configured): `openrouter/meta/muse-ember-1.1:free`
  via loopback alias `hermes-smoke-free`; observed posts 2×8=16;
  loop dispatch accounting 40/40; $0.
- Candidate code hashes are in the JSON (`codes_by_trial_sha256`);
  Arm A codes are the frozen runner specs, Arm B produced no code.
- The bwrap fix in HEAD (bind lexical + resolved interpreter
  prefixes) is what makes the v2 bwrap eval pass under uv-managed
  CI interpreters; it does not change candidate scoring.

## Learning

(1) Signal: on the v2 contract, none of the six frozen
liquidity/volume/volatility-conditioned specs passes the
preregistered gate; the closest (mom12_1/vol, IC 0.01584) is still
below the incumbent's own IC and the adjusted floor. Standalone
low-volatility (untested since campaign 1) is negative IC as
defined. (2) Interface/infra: the #332-hardened isolated relay
worked end-to-end — the binding constraint moved upstream to free-
tier slug availability. Campaign 3's Arm B result is an availability finding, not a model finding.
