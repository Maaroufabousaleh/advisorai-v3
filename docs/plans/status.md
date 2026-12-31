# Implementation status and gate evidence

## Current planning policy addendum — 2026-09-30

This addendum supersedes planning assumptions only; it does not update, erase,
or reinterpret the factual measurements below. Those dated status entries,
including model runs, failed/aborted roots, hashes, and old gate states, remain
as recorded.

The product target is an owner-operated session workstation, typically about
5–8 hours per active session, with clean stop and safe restart after hours or
days offline. Session lifecycle, state recovery, paper/testnet reconciliation,
permitted data catch-up, PIT correctness, and bounded resource cleanup are
primary future implementation/validation requirements. Continuous 24-hour or
60-day uptime is no longer the primary workstation admission criterion.

Implementation readiness and operational admission are separate. Safe typed
and quarantined Evidence Council, Decision Model, session lifecycle, Hermes,
Research Brain, Alpha Team, experiment registry, outcome memory, and dashboard
work may proceed before earlier admission gates pass. Promotion and authority
remain controlled by versioned gates. No historical gate result is changed by
this policy note. See [phase plans](README.md) and
[session-oriented runtime plan](session-oriented-runtime.md).

The historical status entries below distinguish implementation coverage from
external evidence and human authorization. A passing unit test does not itself
create operational admission. Duration-specific rows below describe the
previous plan where dated and do not supersede the 2026-09-30 workstation
policy addendum.

## Current protected Phase-4 prediction-contract checkpoint — 2026-08-18T23:31:16Z

Clean main is `c10203e79ddea88a6f1f5034af1625438b75b8bb`. The protected
forward generation remains running and must not be modified: collector PID
`59671`, resource sidecar PID `61721`, and Chronos PID `80779`. The source
root has 6,380 raw responses, 672 normalized bars, and 46 completed cases
(23 BTCUSDT / 23 ETHUSDT) at the recorded checkpoint, against the frozen
64-per-symbol target. It is credential-free and order-write-free. No terminal
audit, utility scoring, or Phase-4 admission decision is permitted while it
remains running.

The baseline ledger is frozen at 15 prospective predictions (10 BTCUSDT / 5
ETHUSDT) with 8 missed cutoffs. Its resume stopped on an identity conflict;
reproduction showed that the scientific payload was unchanged and only
`generated_at` and `runtime_latency_ms` differed. The sanitized reproduction
evidence is
`artifacts/phase4/v3core-forward-incidents/20260818T235000Z-baseline-resume-conflict-reproduction/baseline-resume-conflict-reproduction.json`
(SHA-256
`e3ad285e5543919e03337e26137d038a85ad624ce0aa5eedeb25d3b3abde13dc`). The
future-run idempotency fix is isolated on commit `185c195`; the protected
baseline root was not resumed or changed.

Chronos has zero predictions and 56 preserved rejections: 48
`INFERENCE_OUTPUT_CONTRACT_ERROR` and 8 missed cutoffs. All 48 contract-error
cutoffs had valid 48-bar healthy contexts. Offline reproduction identified
the precise defect: `ForwardPredictionRecord(extra="forbid")` rejected 14
candidate provenance, native-interval, device, and resource fields emitted by
the worker. The reproduction evidence is
`artifacts/phase4/v3core-forward-incidents/20260818T232903Z-chronos-output-contract-reproduction/chronos-output-contract-reproduction.json`
(SHA-256
`fbef12797f6f23175c0d602ade117d66ce5c60079a568d924940035ce2e24a1f`). The
schema correction is isolated on commit `9c33fc4`; PID `80779` and its root
remain untouched.

The nonterminal structural coverage report is
`artifacts/phase4/v3core-forward-coverage/20260818T233116Z-live-structural-diagnostic/phase4-forward-coverage-report.json`
(SHA-256
`95700fb356cc37ceef77855f17bbd8b8732855d70cd05f97640152dd071536f7f`). The
frozen preregistration requires the five mandatory baseline identities and
the 64-per-symbol case minimum, but does not require those baseline
predictions to have been prospectively persisted in the live ledger; the
materializer permits strictly cutoff-causal baseline regeneration after a
sealed root. Chronos predictions are required if Chronos is scored, but no
separate candidate-per-symbol minimum is encoded. Phase 4 remains pending;
Phases 5–7 remain closed.

## Current Phase-4 admission-contract decision — 2026-08-19T00:52:05Z

The protected source root remains RUNNING under collector PID `59671`,
resource sidecar PID `61721`, and original Chronos PID `80779`. Its latest
read-only status contains 6,674 raw responses, 704 normalized bars, and 48
completed cases (24 BTCUSDT / 24 ETHUSDT), with target end
`2026-08-22T19:35:06.869338Z`. The root remains credential-free and
order-write-free; terminal audit and scoring remain prohibited.

The executable Phase-4 reviewer at
`scripts/review_phase4_utility.py:852-1027,1174-1230` defines
`candidate_models` as every measured model outside
`MANDATORY_BASELINES`, and sets `robust_candidate_admission` from
`any_admitted` over that non-baseline set. Therefore a baseline-only result
cannot produce `PASSED` under the current formal contract. The plan's exit
gate likewise requires a model to add past-only calibrated net utility or
useful risk information over mandatory baselines. There is no requirement for
TTM-R2, Chronos, a neural model, or a foundation model specifically; there is,
however, an explicit non-baseline candidate requirement in the current
reviewer.

If Chronos is scored, `evaluate_paper_utility()` requires every included model
to cover the exact complete observation ID set. The current V3-Core target
therefore implies 128 candidate predictions (64 per symbol), with the Phase-4
review policy also requiring a 16-per-symbol holdout and 20 prior observations
for rolling calibration. Partial Chronos coverage is not intersected
automatically: partial input is rejected, while omitted Chronos is not scored
and leaves `robust_candidate_admission` unsatisfied.

At the checkpoint, 40 cases per symbol remained. The next eligible cutoff was
`2026-08-19T01:00:00Z`; at most 90 complete hourly cutoffs could close before
the immutable deadline under perfect continuity. Numerical candidate coverage
was therefore still theoretically reachable, but a corrected Chronos worker
was not launched: PID `80779` remains a protected CUDA worker, and the
resource contract permits only one GPU family resident at once
(`GpuModelLease` / global GPU lease cap). The corrected implementation remains
isolated at `9c33fc4`; no old root was patched or backfilled. This is the
resource-safety decision, not a claim that Chronos coverage is complete.

## Fresh replacement forward run — 2026-08-17

The earlier forward root is preserved as `OPERATOR_INTERRUPTED / INCOMPLETE`
because the operator intentionally shut down the laptop. The classification is
recorded at
`artifacts/phase4/v3core-forward-incidents/20260817T192126Z-operator-interrupted/classification.json`
(SHA-256
`678450a5d5e1b4c8cd79a75303ffc174e6c29ef85de9d75c2cb664f4f78fd970`). No
collector crash, provider failure, or implementation failure is claimed, and
the old root is not resumed, extended, backfilled, or concatenated.

A new credential-free forward generation is running at
`artifacts/phase4/v3core-forward/20260817T193400Z-operator-interrupted-replacement-r1/`
under PID `59671`, bound to commit
`0e23c0b6a94ac87df7e5cc9fa0e552cb9adb50c5`, the frozen v5 preregistration,
and the passed Phase-3 gate. Its fixed target end is
`2026-08-22T19:35:06.869338Z`; public Binance market-data GET is the only
network surface, with `credentials_loaded=false` and
`order_writes_attempted=false`.

The resource sidecar is PID `61721` at
`artifacts/phase4/v3core-forward-resource/20260817T193400Z-operator-interrupted-replacement-r1-sidecar-r1/`;
the baseline ledger is PID `60814` at
`artifacts/phase4/v3core-forward-predictions/20260817T193400Z-operator-interrupted-replacement-r1/`.
Both are separate from the collector and bound to the same frozen generation.
The first sidecar launch attempt failed before its first observation because an
orchestration command pre-created the directory required to be created
atomically. It did not affect the collector or any source evidence. The
sanitized classification is
`artifacts/phase4/v3core-forward-resource-incidents/20260817T193725Z-sidecar-launch-directory-protocol/classification.json`
(SHA-256
`b652681c71c9e7e34c2ffa0a2572986877207e0e7891659b9dfcc0c556e1461e`); the
corrected sidecar root has identity-matched samples.
The TTM-R2 worker was run once against this source and correctly recorded the
qualified 512-value runner versus 48-bar V3-Core mismatch, with zero
predictions, zero network calls, and no credentials. TTM-R2 remains
`QUARANTINED / INCOMPATIBLE_WITH_48_BAR_ROLE`.

Chronos-2-small was requalified offline against its existing pinned local
checkpoint and current worker identity. The compatibility evidence is
`artifacts/phase0/model-runtime-qualification/chronos-v3core-compatibility/20260817T194802.642906Z/chronos-2-small.json`
(SHA-256
`c282864ff939c1ea7bf7dc6dcf219bc4fb48cbd99fdfa0637f86aa0472d8471a`). The
runtime accepts 32–8192 context values and returns 30 values; a real isolated
48-value smoke passed with deterministic output, offline mode, and no
credentials. This clears the old worker-hash quarantine for challenger
coverage only. No prospective utility prediction or promotion was made.

The compatible Chronos challenger is now running prospectively in a separate
isolated worktree under draft PR #189. PID `80779` uses commit
`7503db435d36f3ba8638a11ab995a79c79b33326` and the fresh source-bound root
`artifacts/phase4/v3core-forward-predictions/20260817T193400Z-operator-interrupted-replacement-r1-chronos-2-small-r1/`.
Its immutable manifest SHA-256 is
`2787c4e5cecc140e4acc5d33c25089bee8e068c120303b1134f3192de301fc88`; the
status snapshot SHA-256 recorded with this checkpoint is
`9be8759c0fddf40fa4a07c34358cfb2df4a388fd782658cf2610d0c479bb522d`.
The worker has made zero predictions and recorded two missed cutoffs rather
than backfilling them; it has zero network calls, no credentials, and no order
capability. This is prospective coverage only, not utility admission.

At the `2026-08-17T23:16:49Z` read-only health snapshot, the active collector
had 90 normalized bars, 0 completed cases, 9 `schema_or_normalization`
failures, 8 rejected cutoffs, and 4 source-health transitions. One BTCUSDT
closed interval was returned with changed content across successive HTTP-200
responses; the collector degraded and then recovered. The pending sanitized
incident record is
`artifacts/phase4/v3core-forward-incidents/20260817T231643Z-btc-closed-bar-revision/incident-classification.json`
(SHA-256
`0d6c402160d8bc09a763375f7e267a8ecd2afb2f5c1c7aa2f0e9fc90069004a5`). This
is not classified as a crash, provider failure, or final implementation
failure. Terminal raw-versus-normalized audit must resolve its admission impact;
the active root has not been changed.

Phase 4 remains `PENDING` until the fresh forward root reaches its target and
passes immutable audit/materialization. Phase 2/3 remain passed, Phase 5–7
remain closed, and the laptop remains running.

## Current post-merge forward-run continuation — 2026-08-17

PR #187 merged at `c10203e79ddea88a6f1f5034af1625438b75b8bb`. The operator
confirmed that collector PID `160717`, resource sidecar PID `161130`, and
baseline ledger PID `173057` were intentionally stopped before the prior
continuation. The preserved roots are classified
`OPERATOR_INTERRUPTED / INCOMPLETE`, not as a crash, provider failure, or
implementation failure. No root was restarted, edited, backfilled,
concatenated, or deadline-extended.

The forward root validated read-only with 734 raw records, 86 normalized bars
(43 per symbol), 2 health transitions, 8 rejected cutoffs, 0 failures, and 0
completed cases. The baseline root has 0 predictions and 5 missed cutoffs. A
fresh root is required for the 64-per-symbol target.

The isolated branch adds two future-run safeguards. Baseline resume now requires
exact equality of source manifest/snapshot, preregistration, Phase-3 gate,
repository and forecasting code, LightGBM code, model roster, context, and
horizon. The shared prediction schema carries candidate runtime identity and
provenance, rejects outcome mutation, and rejects conflicting duplicate payloads.

The separate TTM-R2 worker consumes only normalized forward bars and the exact
approved local runtime admission. The admission files were verified read-only,
including the checkpoint, lock, environment, launcher, pyvenv, and runner
hashes. The approved runner's 512-value input contract does not match the frozen
48-bar V3-Core context. The worker therefore records a sanitized quarantine
state and emits no predictions; it does not pad, interpolate, call an alternate
model path, load credentials, make network calls, or submit orders.

Phase 4 remains `PENDING` on fresh independent cadence evidence and robust
candidate admission. Phase 2/3 remain passed; Phase 5–7 remain closed. The TTM
follow-up remains separate from the merged collector PR. The laptop remains
running.

## Current V3-Core forward PIT collector — 2026-08-12T21:18:35Z

PR #186 is merged on main at `5514a4cac8771d23c9f7e113e922c9ba9df1ecee`.
Draft PR #187 is on `agent/phase4-forward-pit-collector` at
`5856b35`; it remains unmerged. The active collector executable is bound to
its unchanged code commit `eeb62f0af2ecba6cfb21f79d81793963241252e0`; later
commits add only offline ledger/materialization code and documentation.

The first real forward attempt is preserved as an implementation-failure
root, not admission evidence:
`artifacts/phase4/v3core-forward/20260812T203740Z-first-independent-pit/`.
Its manifest SHA-256 is
`5a774eed7f27d71e8fdead35e661d826bfc080abbcb950a452c7d8250edab4e9`, and its
status SHA-256 is
`077b4a8b70dc4a67103c9499ec44610c94ff1fc49c621b890f9d9920d8f7c83a`.
The collector correctly reached public Binance data, but incorrectly treated
the later receipt of an unchanged closed bar as a conflicting normalized bar
because receipt metadata was included in identity comparison. The sanitized
classification is preserved at
`artifacts/phase4/v3core-forward-incidents/20260812T204700Z-repeated-closed-bar-normalization/incident-classification.json`.
The root was not edited, concatenated, or reused.

Commit `4949b5cc5b494ab6ff79c0ff40118219773d6277` fixes that defect: raw
receipts remain append-only, while unchanged closed bars are normalized
idempotently. Commit `eeb62f0af2ecba6cfb21f79d81793963241252e0` additionally
requires resumed roots to match the original collector/module/code hashes.
The focused forward/cadence suite passes 27 tests after the fix.

The corrected v5 preregistration is frozen at
`artifacts/phase4/v3core-cadence-preregistration/20260812T204444Z-v3core-1h-5m-reobserve-fix-v5/`:
evidence SHA-256
`5a867b9c68f9a90593990a820f612bf3fd66670933d680a75ddd521762da1ffd` and
manifest SHA-256
`1aec860d56e9cf5d78ebb441ba5077bc93da157239c092682a76ca49be76910e`.
It remains pre-outcome, with `network_calls = 0`,
`credentials_loaded = false`, and `order_writes_attempted = false`.

A fresh independent root is now running at
`artifacts/phase4/v3core-forward/20260812T204505Z-first-independent-pit-r2/`.
The collector is PID `160717`, started at
`2026-08-12T20:45:11.984069Z`, with target end
`2026-08-17T20:45:11.984069Z`; its manifest binds code commit
`eeb62f0af2ecba6cfb21f79d81793963241252e0`, source snapshot hash
`f41af27a93dfbee5b4c67cff2570cb80de09004133b84e2eb0f0ffd2546b0b9a`, and
preregistration SHA above. It uses only the reviewed public
`data-api.binance.vision` klines GET for BTCUSDT/ETHUSDT, with credentials and
order writes disabled. The separate resource sidecar is PID `161130` at
`artifacts/phase4/v3core-forward-resource/20260812T204505Z-first-independent-pit-r2/`;
it is bound to process start ticks `6203958` and command SHA-256
`51f51380cd07cedbc531a04eb835889c1f814b3788a24a0bb40e74ad499d4874`.
At launch review it had two normalized bars, zero failures, and zero completed
cases; no outcome is counted before its one-hour horizon closes.

The offline completion boundary is implemented in
`scripts/materialize_phase4_v3core_forward_input.py` and covered by two
focused refusal tests. It accepts only a terminal `target_reached` root whose
per-symbol minimum, manifest hashes, case hashes, source identity, and
forward/Phase-3 admission flags validate; it writes a new immutable
`V3CoreEvaluationInput` and never changes the acquisition root or makes a
network call. It has not been run because the active root is incomplete.

The pre-outcome baseline ledger worker is running separately under PID
`173057` at
`artifacts/phase4/v3core-forward-predictions/20260812T211500Z-baseline-ledger-r2/`.
It reads only the normalized spool, emits naive, drift, seasonal-7, linear,
and LightGBM predictions before their cutoff, and uses a hash-chained typed
ledger plus a separate outcome-link schema. Its manifest records
`network_calls = 0`, `credentials_loaded = false`, and
`order_writes_attempted = false`. TTM-R2 is not silently replaced; it remains
an ungenerated challenger pending its separate runtime worker boundary, while
Chronos remains quarantined for its identity mismatch.

Implementation verification at code head `ef1ec1c`: full pytest `746 passed`
with 28 warnings; acceptance phases passed
`134/152/126/117/93/34/10/11/27/18/5`; Ruff, repository format, lock check,
compilation, dashboard build, diff hygiene, and tracked secret/weight checks
passed. These checks do not close the time-dependent forward PIT gate.

Phase 4 remains `PENDING` on fresh independent V3-Core cadence evidence. The
collector is durable, append-only, restartable only with matching immutable
configuration/code identity, and does not grant any model or agent execution
authority. Phase 2/3 remain passed; Phase 5–7 remain closed; archive/rclone is
untouched.

## Historical V3-Core forward PIT collector contract — 2026-08-12T20:33:06Z

PR #186 is merged on main at `5514a4cac8771d23c9f7e113e922c9ba9df1ecee`.
The focused follow-on implementation is on branch
`agent/phase4-forward-pit-collector` at commit
`80b3c5eb6c0055b81e224bbc833b8a9e240906eb`; it has not been merged.

The v3 cadence correction is frozen before acquisition. A forward case now
uses the 48 closed five-minute bars ending one observation before the hourly
cutoff, because a bar ending exactly at the cutoff cannot have been locally
received by that cutoff. The following 12 bars are the future one-hour outcome.
This prevents actual receipt timestamps from making every forward case
impossible while preserving strict causal availability.

The new immutable preregistration is
`artifacts/phase4/v3core-cadence-preregistration/20260812T203306Z-v3core-1h-5m-causal-v3/`:
evidence SHA-256
`fa7920ac365c63ea73ffb2a446d0ba5f19b7af5a0c1d92552ac7af891b0cded4` and
manifest SHA-256
`58a73993997009239252764b698bd082c857a4605f7c3423abb1f35740f4429d`.
It binds `advisorai.phase4.v3-core-cadence.v3`, plan
`phase4-v3-core-1h-5m-v3`, the credential-free Binance market-data-only REST
surface, BTCUSDT/ETHUSDT, 5m observations, 4h context, and a 1h horizon.

The dedicated collector is
`scripts/collect_phase4_v3core_forward.py`. It has no secrets or credential
resolver, permits only public GET klines on
`https://data-api.binance.vision/api/v3/klines`, writes each raw response
before normalization, preserves repeated receipts in a hash chain, records
sanitized failures and health transitions, and records rejected cutoffs rather
than filling gaps. No forward network data has been acquired yet; the durable
64-valid-cases-per-symbol collection remains the next operational action.

Focused forward/cadence tests pass `27`; full pytest after the v3 correction
passes `740` with 28 warnings. Phase 4 remains `PENDING` on
`fresh_independent_v3core_cadence_pit_evidence`; no model is promoted and
Phase 5–7 remain closed.

## Historical V3-Core PIT provenance hardening — 2026-08-12T19:58:26Z

PR #186 was the focused draft continuation from merged main
`13323cd2ad1fd8ae0f8690b10f5909c87ccc31ae`. The contract-hardening commit is
`6b2ed741650f9de0f51e8db921aefb507979d0d3`; it changes no Phase-2/3 gate,
execution adapter, credential scope, or model role.

At that historical checkpoint the cadence contract was version
`advisorai.phase4.v3-core-cadence.v2`; it was superseded by the causal v3
correction above. It required a nested `V3CoreBarProvenance` record containing distinct
`interval_end`, `provider_available_at`, `collected_at`, optional provider event
time, availability basis, evidence class, source-health state, source snapshot
hash, raw-record hash, and normalized-record hash. Forward admission bars must
be `forward_observed` and prove provider availability no later than local
collection; context is admissible only when local collection is at or before
the cutoff. Historical development bars must be `historical_backfill` and carry
a separately reviewed availability-contract identifier and SHA-256; their late
local collection timestamp cannot masquerade as forward PIT possession.

The Phase-4 public data surface is pinned to Binance's credential-free
market-data-only endpoints: REST
`https://data-api.binance.vision/api/v3/klines` and WSS
`wss://data-stream.binance.vision/ws`. The surface is explicitly read-only,
credential-free, limited to BTCUSDT/ETHUSDT, and rejects the standard Binance
production API host, Spot Testnet execution host, arbitrary hosts, non-HTTPS/WSS
URLs, credentials, and write capability. Existing historical Phase-3 evidence
using its then-reviewed source endpoints is preserved unchanged.

The corrected immutable preregistration is
`artifacts/phase4/v3core-cadence-preregistration/20260812T195826Z-v3core-1h-5m-provenance-v2/`:
evidence SHA-256
`ca09ee9d62eccbd017287eebc8864e34d339d8e2a3eb2168826853a7fdd0fed8` and
manifest SHA-256
`6962c7a882a11969262484e03b3c6cdb7627e27e3d23d1ffab7ffde23f8883fd`.
The earlier v1 preregistration remains immutable and is superseded by this
versioned correction. Status remains `PENDING_FRESH_PIT_DATA`; no data was
acquired, no credentials were loaded, and no order was submitted.

The input builder now requires an explicit `--evidence-class` and rejects
mixed-source, mixed-class, duplicate, missing, unavailable-at-cutoff, and
future-leaking cases. Focused provenance/endpoint coverage passes 18 tests.
Chronos-2-small remains quarantined on the preserved worker/runtime identity
mismatch. Phase 4 remains `PENDING` on `robust_candidate_admission`; TTM-R2 is
still `CHALLENGER`, TTM-R3 is `RESEARCH_ONLY`, and Phase 5–7 remain closed.

Contract-correction verification passes full pytest (`731 passed`, 28 warnings),
all eleven acceptance suites (`134/152/126/117/78/34/10/11/27/18/5`), Ruff,
format, lock, compileall, dashboard build, `git diff --check`, tracked-secret
hygiene, and tracked-model-weight hygiene. These checks do not admit Phase 4.

## Current V3-Core cadence Phase-4 continuation — 2026-08-12T18:58:28Z

PR #185 is merged at main `13323cd2ad1fd8ae0f8690b10f5909c87ccc31ae`. This
focused continuation is based on that clean main at
`53cdc9eba5f57ce54e87348f04320b138d82fa8d`; it adds an offline typed
evaluation boundary for the configured V3-Core cadence without changing Phase
2, Phase 3, execution, credentials, or model authority.

The contract is implemented in
`src/advisorai/phase4/v3core_cadence.py`, exported through
`src/advisorai/phase4/__init__.py`, and exercised by six focused tests in
`tests/models/test_phase4_v3core_cadence.py`. It fixes the evaluation universe
and cadence at BTCUSDT/ETHUSDT, 5-minute observations, 4-hour context, and a
1-hour outcome. It requires one provider/source identity per case,
cutoff-bounded context, contiguous context/outcome bars, and deterministic
context-only regime labels. It never acquires data, loads credentials, or
submits orders.

The immutable preregistration is
`artifacts/phase4/v3core-cadence-preregistration/20260812T185716Z-v3core-1h-5m-prereg-v1/`:
evidence SHA-256
`1bbe362240a1fb136a074117f734e270afcef3cf0be6f6af34e81dc3c2631e00` and
manifest SHA-256
`ffce302f99e27317f5a9c38520d5170fb0a39b8e7332657e6c9aad87324a085c`.
The preregistration freezes TTM-R2 and Chronos-2-small as the first candidate
families, the five mandatory baselines, causal latency cases, four modeled cost
scenarios, minimum sample policy, and chronological evaluation rules.

Measurement status is `PENDING_FRESH_PIT_DATA`. Existing Phase-3 r7 samples are
source-health/order-book qualification telemetry, not a contiguous 5-minute
OHLCV case set with four hours of prior context and one-hour future outcomes.
The consumed daily Phase-4 input is explicitly not reused. No data was acquired
or concatenated to manufacture cases. The next legal action is a
reviewed/accumulated independent 5-minute PIT window, followed by
`scripts/build_phase4_v3core_cadence_input.py` and the frozen evaluation path.

Chronos-2-small was audited once against its preserved runtime identity. The
fresh offline audit is
`artifacts/phase0/model-runtime-qualification/chronos-v3core-identity-audit/20260812T185828.820414Z/chronos-2-small.json`
with SHA-256
`62b971745a7536cf45fd30944a14919b570200a0382ed1dd54512a2570f9785b` and
manifest SHA-256
`f17c441abd7c14140806bab872150d9b1c08f77b664a6b083c4e813820bb2eff`.
It remains `QUARANTINED` because the current worker hash does not match the
preserved measured runtime hash; no mismatch was waived and no model was
promoted. Phase 4 remains `PENDING` on `robust_candidate_admission`; TTM-R2
remains `CHALLENGER`, TTM-R3 remains `RESEARCH_ONLY`, and Phase 5–7 remain
closed. Global Phase-0 private-route/archive gates remain separate.

Verification for this focused branch passed full pytest (`719 passed`, 28
warnings), all eleven acceptance suites
(`134/152/126/117/66/34/10/11/27/18/5`), Ruff, repository format, lock check,
compilation, dashboard build, `git diff --check`, tracked-secret hygiene, and
tracked-model-weight hygiene. These are implementation checks only and do not
open Phase 4 or any later gate.

## Current Phase-4 signal-policy research — 2026-08-12T19:00:00Z

PR #184 is merged at main `4b9ca30353132804eff559abd9220821493b9366`. This
continuation adds only an offline, deterministic forecast-to-signal research
boundary; Phase 2 and Phase 3 were not reopened, no data was acquired, no
credential was loaded, and no order was submitted.

The immutable research root is
`artifacts/phase4/signal-policy-research/20260812T192000Z-ttm-r2-development-policy-v1/`.
Its evidence SHA-256 is
`8b7ce10d0beba1562abb9f46fda3906b9094d427ffb289329297157c804e3c48`.
The evidence binds the frozen input SHA-256
`38fa4aef19d9e3c030749083e3c85cb1b7ba9fec99e86ea01d5a59b798e0067c`, the
measurement SHA-256
`2a79d08314717f18c4d4286f40e623c90ddf800a2dbbc06a7b25f89ae369d7fe`, and the
corrected pending-review SHA-256
`c5117a011dc118687bfa2b1aea55e5b0cc76c42929e6e360ce86fb063880c867`.

The bounded policy search contains 13 typed candidates: sign-only, magnitude,
edge-over-cost, hysteresis, cooldown, and confidence families. It uses 32
chronological tuning observations plus 16 validation observations per symbol;
the existing final 16 observations per symbol are explicitly
`CONSUMED_AND_NOT_REUSED` and were not scored as a candidate policy or used for
selection; the full-input economic decomposition is separately labeled
diagnostic-only. No
candidate produced positive conservative-cost incremental value on validation;
the best result was the flat confidence policy at `0` bps, so no policy was
frozen or promoted. Full diagnostic decomposition records TTM-R2's 108 turnover
units, 55 signal changes, 49.243883 bps modeled break-even all-in cost, BTC/ETH
and regime slices, and primary-only turnover versus LightGBM and drift.

Phase 4 remains `PENDING` solely on `robust_candidate_admission`; TTM-R2 remains
`CHALLENGER` and TTM-R3 remains `RESEARCH_ONLY`. The study cannot support a
PhaseGateRecord because the old holdout is consumed and no independent future/PIT
window was acquired. Chronos-2-small, Kronos-mini, and Kronos-small remain
quarantined on their preserved runtime-admission evidence; no ensemble was
evaluated. Phase 5–7 remain closed.

## Current corrected Phase-4 reviewer audit — 2026-08-12T16:25:00Z

Historical checkpoint superseded by the current signal-policy checkpoint above;
PR #184 was subsequently merged.

PR #184 remains draft and unmerged. The corrected reviewer/test implementation
is at `52342b1093dc95dd0358257cdd8999cb2935479b`; `main` remains
`056a39d5641c81330dd89668e117108e1fa1bf5c`. No Phase-2/3 evidence, timed
stability root, data source, credential, or order path was reopened or changed.

The preserved robustness-v2 evidence is historical and unchanged. The current
fresh review is
`artifacts/phase4/formal-review/20260812T162500Z-btc-eth-64x2-reviewer-v2-final/`:
review SHA-256 `c5117a011dc118687bfa2b1aea55e5b0cc76c42929e6e360ce86fb063880c867`,
checklist SHA-256 `50ef16346c73fc0d64247114dad73ecde28143e0a48468f55b7524fb4463b58b`,
and pending gate-record SHA-256
`18a05e1769a5356b860800ea2c7a84fb241385ba7884bf7e9c7d3865ebc28a18`.
It reuses the immutable input SHA-256
`38fa4aef19d9e3c030749083e3c85cb1b7ba9fec99e86ea01d5a59b798e0067c` and
measurement SHA-256
`2a79d08314717f18c4d4286f40e623c90ddf800a2dbbc06a7b25f89ae369d7fe`.

The rolling calibration defect is corrected: residual history is
`abs(predicted_return_bps - realized_return_bps)`, strictly earlier than the
current cutoff, isolated by instrument and model, with deterministic minimum
history and native-interval preservation. Adversarial regression coverage now
passes for signed-error polarity, mixed/zero errors, future leakage, same-cutoff
leakage, instrument isolation, insufficient history, and invalid native bounds.
TTM-R2 calibration is full `0.73863636` and holdout `0.75` against `0.80`
nominal, within the review tolerance; `past_only_calibration` is no longer a
blocker.

The daily latency policy now distinguishes measured runtime plus zero-bar
10-second/1-hour operational proxies from non-operational +1/+2-bar severe
signal-decay stress. The next-bar stress remains reported (`-1950.94` bps
incremental for TTM-R2) and is not relabeled as normal AdvisorAI latency. Cost
stress remains substantive: conservative all-in cost is 23 bps/turnover and
TTM-R2 incremental utility is `-181.04` bps; its model net-zero break-even is
`49.243883` bps/turnover. TTM-R2 remains `CHALLENGER`; TTM-R3 remains
`RESEARCH_ONLY`; Phase 4 is `PENDING` only on `robust_candidate_admission`.

The walk-forward audit verifies cutoff-bounded case construction, per-cutoff
simple baselines/LightGBM, frozen TTM inference, and an untouched holdout. The
immutable generation artifact did not record source hashes; the reviewer
therefore binds case/baseline methodology to its recorded commit and records
the current input-preparation hash without claiming stronger provenance.
Full pytest passes `703` tests with 28 warnings; all eleven acceptance suites
pass `134/152/126/117/50/34/10/11/27/18/5`; Ruff, format, lock, compilation,
dashboard build, diff hygiene, and tracked-secret/model-weight checks pass.
Phase 5–7 remain closed; no model promotion or authority change occurred.

## Current Phase-4 formal review checkpoint — 2026-08-12T04:50:00Z

Main at review start: `056a39d5641c81330dd89668e117108e1fa1bf5c`. Phase 2 and
Phase 3 remain formally passed; no predecessor or Phase-3 durability evidence
was reopened. The Phase-4 reviewer and regression tests are implemented, but
the gate is still `PENDING_REVIEW`.

Final verification passed full pytest (`692 passed`, 28 warnings), all eleven
acceptance suites (`134/152/126/117/39/34/10/11/27/18/5`), Ruff, repository
format, lock check, compilation, dashboard build, and `git diff --check`.

The fresh immutable chronological input has 128 observations (64 BTCUSDT and
64 ETHUSDT), 32 untouched holdout observations, and 896 predictions. It is
bound to the frozen Binance public snapshot hash
`0f84a34fb0537ecb0305cd8e5fd07e5d2dfa14500dbb61961168ee5351f55546` and has
input SHA-256 `38fa4aef19d9e3c030749083e3c85cb1b7ba9fec99e86ea01d5a59b798e0067c`.
The corresponding measurement report SHA-256 is
`2a79d08314717f18c4d4286f40e623c90ddf800a2dbbc06a7b25f89ae369d7fe`.

The formal offline review is at
`artifacts/phase4/formal-review/20260812T045000Z-btc-eth-64x2-robustness-v2/`:
review SHA-256 `64b9080176109ab12ce58cbd68b5e2160115537e5e4f75cba175c0051515bee3`,
checklist SHA-256 `16e485072f23ffbdccea463b82fa0765d7691d380db57679e38d4cb173b65154`,
and pending gate-record SHA-256
`a7a99bc18d52e8bcbd49c9ecb625564c4b363b497b4a4708ba89fc40f989d36c`.

The exact blockers are `past_only_calibration` and
`robust_candidate_admission`. TTM-R2 is `CHALLENGER`: full incremental utility
`+610.96` bps and holdout `+129.89` bps, but rolling coverage is `0.56818` at
`0.80` nominal, conservative-cost incremental utility is `-181.04` bps, and
next-bar delay incremental utility is `-1950.94` bps. TTM-R3 is
`RESEARCH_ONLY` with full incremental utility `-10302.69` bps and holdout
`-4828.28` bps. No model is promoted. Phase 5–7 remain closed.

The optional Chronos challenger remains quarantined because its existing
immutable runtime-admission root pins a different worker hash; this was
preserved as generation evidence and not bypassed. No network, credentials,
order writes, RiskKernel/OMS changes, or live-capital actions occurred.

## Current Phase-2/3 admission and Phase-4 measurement checkpoint — 2026-08-12T01:42:00Z

The current implementation/evidence anchor is `cd2b09066096977ac38ddb6dd756339fea9a4330`.
It is merged in main at `b6a72834398465271f9be08e372d292286671fb8` (PR #182).
Phase-0 selected model roles remain qualified; global Phase 0 remains separate
and pending its private-route/archive prerequisites. No timed stability root,
Phase-3 durability root, or Binance order was reopened or created.

Verification for this continuation passed full pytest (`687 passed`, 28
warnings), all eleven acceptance suites
(`134/152/126/117/34/34/10/11/27/18/5`), Ruff, format, lock, compilation,
dashboard build, `git diff --check`, tracked-secret/model-weight checks, and
the offline Phase-2–4 focused suites. These are implementation and measurement
checks; they do not open Phase 5, Phase 6, Phase 7, or live capital.

Phase 2 is formally `PASSED` from the existing Binance Spot Testnet
authenticated-read and supervised no-fill/cancel evidence. Its checklist is
`artifacts/phase2/formal-admission/20260812T013500Z-post-phase2-commit/phase2-admission-checklist.json`
(SHA-256 `c417e52d8a38e496b234c397fe2a1600ccca00d6bdfc70a7f60e93445300a2e8`),
and its immutable gate record is
`artifacts/phase2/formal-admission/20260812T013500Z-post-phase2-commit/phase2-gate-record.json`
(SHA-256 `efb9d678e72f9785c3d9162660ead6cd434af6108249de73a42a08dd9a64bdae`,
canonical hash `5ea9a4ff9a51b3e5f79eab3946a34cc0eca65df9717b2d8b01189dc2a64171fc`).
The no-fill/cancel path remains Phase-2 venue qualification; real fill and
external attribution remain Phase 6.

Phase 3 was re-evaluated offline against that passed predecessor and is
formally `PASSED`. The latest checklist is
`artifacts/phase3/formal-admission/20260812T013505Z-with-passed-phase2-post-phase2-commit/phase3-admission-checklist.json`
(SHA-256 `57b3c32984320d53cf889fb77d4238907c13a38c93727bc7f7d0d55dc5dbee45`),
and the gate record is
`artifacts/phase3/formal-admission/20260812T013505Z-with-passed-phase2-post-phase2-commit/phase3-gate-record.json`
(SHA-256 `4e00850787cc6dcd95cadcd6152f74d4875bf480d219d07736706dd47a11d232`,
canonical hash `a8f646d49edf716f201b9da015080872b0f14170128138d569446ec63119c4e3`).
The required Binance public BTC/ETH source passed; Coinbase Sandbox ETH-USD
absence and GDELT HTTP 429 remain preserved non-gating external outcomes.

Phase 4 is `OPEN_FOR_MEASUREMENT`, not admitted. The dependency decision is
`artifacts/phase4/formal-dependency/20260812T014100Z-phase3-and-role-contract-v2/phase4-predecessor-dependency.json`
(SHA-256 `8c2154feac271a9f6e6744d755a90d4c56873a784498ad6ff5b77d710c25dd28`).
It requires the passed Phase-3 record, the qualified selected roles, and the
mandatory baseline roster; it does not silently require the unrelated global
Phase-0 route/archive gate for measurement.

The canonical real, offline-after-acquisition utility measurement uses 64 frozen
point-in-time BTC/ETH observations and 448 predictions (mandatory baselines,
TTM-R2 control, and TTM-R3 challenger). The input is
`artifacts/phase4/real-utility-input/20260812T023000Z-btc-eth-daily-snapshot-ttm-r2-r3-v3/phase4-paper-utility-input.json`
(SHA-256 `e95d3937e966902f452754f764ea50c59add4852158bf4457607c66fab36a036`); the
report is
`artifacts/phase4/utility-evaluation/20260812T023015Z-btc-eth-daily-ttm-r2-r3-baselines-v3/phase4-paper-utility-evidence.json`
(SHA-256 `2da6b6576a4679fa688920de41a360a8d5f865664e3f608e3ba4410e2c26a2aa`).
It is `measured_pending_review`, with `phase4_admission_opened=false`, no
network calls, and no execution writes. TTM-R2 net utility was `5248.14` bps,
above the strongest measured baseline at `2485.98` bps; TTM-R3 measured
`1468.25` bps and did not add incremental utility. The cost scenario is
conservative rather than historical tick-level measurement. Runtime latency was
measured, but interval calibration, latency sensitivity, and formal review
remain pending. No model is promoted and Phase 5–7 remain closed.

## Current formal-admission checkpoint — 2026-08-12T00:45:13Z

Clean `main` before this docs refresh is
`d9f2bb9d6738b3850ebd7798821b31e662b1d263`. The new offline formal evaluator
(`scripts/evaluate_phase3_gate.py`) and four regression tests create a complete
machine-readable Phase-3 checklist and dependency-aware `PhaseGateRecord`
without network access, credentials, collector startup, or order authority.

Checklist:
`artifacts/phase3/formal-admission/20260812T004513Z-contract-review/phase3-admission-checklist.json`
(SHA-256
`0cd305d79d70a7427100437b977ce028cb643fc885d680a113312b11d3a0a79c`). It
classifies all 21 requirements: 16 mandatory evidence requirements are
`SATISFIED`; GDELT availability is `EXTERNALLY_BLOCKED` but non-gating because
its dependent path safely abstains; Coinbase Sandbox ETH-USD is provider-truth
`EXTERNALLY_BLOCKED` and non-gating; LSE is `OPTIONAL`; equity SEC/ALFRED is
`NOT_APPLICABLE`.

The immutable pending record is
`artifacts/phase3/formal-admission/20260812T004513Z-contract-review/phase3-gate-record.json`
(SHA-256
`0ee4b783c1afa943fb8a9e94ca29ea2c358d6b7e68ba097fd224fd96614d4bbe`). Its only
mandatory blocker is `phase_2_formal_predecessor`: the dependency-ordered
registry has no currently valid passed Phase-2 predecessor record. Phase 3 is
therefore `PENDING_BASE_GATES`, not admitted. The r7 root was not reopened, no
duplicate durability run was launched, Phase 4 was not run, and archive/rclone
remains externally deferred. Selected Phase-0 model roles remain independently
qualified; global Phase 0 remains separate.

## Current terminal-review checkpoint — 2026-08-11T23:17:07Z

Current executable main anchor is `d5bfde76ed3cacaba365f3d7981db5a756eaf314`
after PR #174; this review started from clean `main`
`6913f2b4feaf71f4fada05a5e9611d7601dd5e8d`.
The selected-model Phase-0 r3 terminal evidence remains unchanged and qualifies
`ttm-r2`, `finsentiment-deberta-v3`, and `finbert-minilm` independently; overall
Phase 0 remains pending its separate private-route and archive prerequisites.
PID `70598` is terminal and was not reopened or modified.
After this review-boundary change, full pytest passes `663` tests with 28
warnings; all eleven acceptance suites pass
`134/152/126/111/27/34/10/11/27/18/5`. Ruff, format, lock, compilation,
dashboard build, diff hygiene, and tracked-secret/weight checks also pass.

The protected Phase-3 r7 root
`artifacts/phase3/public-market-data-durable/20260811T182252Z-four-hour-r7-validator-fix`
completed a genuine four-hour window from
`2026-08-11T18:23:11.356614Z` through the target
`2026-08-11T22:23:11.356614Z`; its final sample ended at
`2026-08-11T22:23:45.037199Z`. It contains 129 contiguous cycles and 774
samples, with config SHA-256
`87abe16e4f16c24bd34e49381915005e0c73f826239c0412c3a81922debaf4c6`, summary
SHA-256
`8839afbdeae42cf587ae9522d2119943f8f5e431fcd4bd6a17a0d26e2449bfde`, and
runner code identity
`b928650c279502b1f759c1584769f881f6c9a7f015ba34896d18c0501463fd0b`.
Credentials and order writes were false throughout. The independent validator
review is `PASS_FOR_REVIEW` with no structural issues at
`artifacts/phase3/public-market-data-validation/20260811T230500Z-four-hour-r7-validator-fix-codex-terminal-review/phase3-qualification-validation.json`
(SHA-256
`dbd9bdc6c96af82ef33ccfbb22557786de6c9d3e72cbfdc97a956cb91c7f32e4`).

R7 recorded zero sequence gaps, duplicates, out-of-order events, and replay
failures. It recorded three Binance stale samples (two BTC and one ETH), 41
severe and two degraded disagreement observations, and 216 of 258 selections
explicitly fail-closed with zero silent substitutions. Binance BTC/ETH were
healthy at the terminal sample; Coinbase remained quarantined and Deribit
disconnect/recovery failures remained classified as external runtime/provider
evidence. The resource sidecar reached `deadline_reached` with no resource
errors across 337 observations; its maximum RSS was 391.7265625 MiB, maximum
VMS 820.6015625 MiB, maximum CPU 9%, maximum file descriptors 18, maximum
internet connections 4, and maximum target-root size 3,068,521,795 bytes.

The original admission evaluator incorrectly treated a stale interval as a
sequence/replay failure. The evaluator fix now keeps those concerns separate
and requires every stale selected source to fail closed or use an explicit
identity-bound, quality-recomputed failover. Focused Phase-3 tests pass 87;
the corrected r7 policy review is `QUALIFIED_FOR_REVIEW` with all checks true
at
`artifacts/phase3/public-market-data-admission/20260811T231500Z-four-hour-r7-validator-fix-codex-policy-review-final/phase3-admission-evaluation.json`
(SHA-256
`d4ad647e1f668b88c78604bd9cd75b94ae925bb9b943117e6adb07cfc8ae7aaa`). The
review used evaluator source SHA-256
`0ea2a57e1a4d7135d8a65bbcf87f4ea5eb288d9b131ec6a56178431d5a4d235e`.
This is a review artifact, not a rewritten r7 root. The measured public
BTC/ETH market-data component is therefore qualified for formal review; the
broader Phase-3 V3-Core source spine and formal `PhaseGateRecord` remain
pending, so no Phase-4 utility evidence has been run or claimed. Archive/rclone
remains externally deferred.

## Current terminal-review checkpoint — 2026-08-11T18:46:29Z

Clean `main` is `ced5d9301a816d89428616d1eb6ce0de48318cf7` after merged PR #171.
PR #169 corrects Phase-3 source-selection validation semantics and adds
positive/negative regression coverage; PR #171 updates both model rosters to
bind the terminal per-role results. Neither change modifies prior evidence.
Full pytest passes `660` tests with 28 warnings; all eleven acceptance suites
pass `133/152/126/108/27/34/10/11/27/18/5`, and repository quality checks
remain green.

The protected Phase-0 r3 terminal review completed at least 24 hours with
`269` cycles and `24.003634` elapsed hours. Its immutable review report is
`PASS_FOR_REVIEW` (SHA-256
`1a6ab92c4f28d456776eac0c89ab099b0c1ef579c729fa8e458e4d5192b06949`) and
qualifies each requested role independently: `ttm-r2`,
`finsentiment-deberta-v3`, and `finbert-minilm` are all `QUALIFIED`. This is
model-runtime evidence only; overall Phase 0 remains pending because the
private route and archive prerequisites are not admitted. PID `70598` was not
restarted or changed.

The protected Phase-3 r6 terminal evidence remains preserved and non-admitted.
The corrected validator audit is `PASS_FOR_REVIEW` (SHA-256
`3ac2d22f3629ff97f08e8172d1fb4aa1a3044251f32b3f0419c7fb1d1feca6d8`), while
the admission evaluator remains `phase3_admission=false` (SHA-256
`e72d0bba6ad8ec9eb204ea5f0892c6972d06362db6ceeaf8b99f6b93436d510b`) because
real Binance BTC/ETH stale intervals caused the continuity blocker. The
original r6 validator failure is preserved as a validator-defect incident;
PR #169 fixes the semantics for future roots rather than rewriting r6.

The fresh four-hour r7 qualification is active at
`artifacts/phase3/public-market-data-durable/20260811T182252Z-four-hour-r7-validator-fix`
(PID `32321`) with resource sidecar PID `32574`. It is public read-only,
credential-free, and write-free; its terminal result is pending. Phase 3 is
therefore still `PENDING_EXTERNAL_EVIDENCE`, and Phase 4–7 have not been
started or admitted. Archive/rclone remains explicitly deferred.

## Current recovery checkpoint — 2026-08-11T13:44:48Z

Clean `main` is `48d913d1ac1c78549b9d1c6115550308cacced19` after PR #167, a
docs-only live Phase-3 checkpoint. The direct Phase-3 runner entrypoint works
under a detached supervisor without an inherited `PYTHONPATH`; failed launch
roots remain preserved and quarantined. Full pytest passed `657` tests with 28
warnings; all eleven acceptance suites passed
`133/152/126/106/27/34/10/11/27/18/5`. Ruff, format, lock, compilation,
dashboard build, diff hygiene, and tracked-secret/weight checks also passed.

The prior r5 window completed truthfully with `774` samples and `6` terminal
samples. Its immutable summary SHA-256 is
`d79a00a980af649e9de228b5d56e5123fb547691f728db57821de0216de90c7c`;
validation is `PASS_FOR_REVIEW` (report SHA-256
`33919b778ca079b916ec61fba7faa6d32bf5555177cbdfc9828b4ae907da9e00`) but
admission is still pending with no healthy primary BTC/ETH source and replay/
continuity failures (admission report SHA-256
`2e38ff83eee96791010182c0997bcd6d5aacd6817fe114dc1e779c02f95e10db`).

The corrected r6 root is active under PID `2943` at
`artifacts/phase3/public-market-data-durable/20260811T124600Z-four-hour-r6-clock-confidence-setsid`,
with resource sidecar PID `4807` under the v3 monitor root. It is a fresh
four-hour run; no prior samples were concatenated. At this checkpoint it has
`192` samples and no terminal sample. All observed Binance BTC/ETH rows are
replay-equivalent and sequence-continuous; Coinbase remains explicitly
quarantined, while Deribit disconnect/recovery events and severe cross-source
disagreement remain preserved as measured fail-closed states. The separate
post-run watcher PID `28569` will write only fresh read-only
validation/evaluation roots after the protected runner and sidecar finish.
Selected-model stability PID `70598` remains untouched at cycle `218` with
terminal target `2026-08-11T18:07:25.593600Z`. Archive/rclone remains
externally deferred.

## Current repository anchor — 2026-08-11

Clean `main` is `fbb010809598d6096b42309f16b5e13dd3e1acb8`, aligned with
`origin/main`, after PR #160. The Phase-3 validator now verifies the sanitized
`latest-health.json` projection against the latest append-only samples,
including source identity, state, freshness, counters, fail-closed state, and
payload-field boundaries. This is `IMPLEMENTED / TESTED`; it does not open
Phase-3 admission. Full pytest passed `655` tests with 28 warnings and all
eleven acceptance suites passed `133/152/126/104/27/34/10/11/27/18/5`.

At `2026-08-11T11:49:14Z`, selected-model PID `70598` remained untouched and
`running` at cycle `196`, with terminal target
`2026-08-11T18:07:25.593600Z`. Phase-3 r5 PID `46864` remained untouched and
`running` at `612` samples with no terminal sample; its target is
`2026-08-11T12:35:59.156509Z`, and resource sidecar PID `47392` remains
active. The r5 post-run watcher PID `91664`, r6 controller, and model terminal
validator remain separate and waiting. Archive/rclone remains externally
deferred and untouched.

Clean `main` is `513a4fae65ddbf8f15b00eac52b8ebc390c6b5b1`, aligned with
`origin/main`, after PR #158. The attachment checkpoint naming PID `13339` and
the two-hour r3 root is stale relative to the live host; the currently
protected processes are model stability PID `70598` and Phase-3 r5 PID `46864`
with resource sidecar PID `47392`. No process was restarted or modified.

## Current continuation update — PR #158 validator hardening

PR #158 merged offline validation for the Phase-3 provider/local timestamp
projection at `513a4fae65ddbf8f15b00eac52b8ebc390c6b5b1`. Future projected roots
must contain complete timezone-aware provider and receipt timestamps with a
consistent provider-timestamp count. Existing roots are classified explicitly
as `legacy_unprojected` and are not rewritten. The change is
`IMPLEMENTED / TESTED`; full pytest passed 653 tests and no Phase-3 admission
state changed.

At `2026-08-11T11:33:35Z`, r5 remained active at 564 samples with no terminal
sample and target `2026-08-11T12:35:59.156509Z`. Model stability PID `70598`
remained untouched at 193 cycles with terminal target
`2026-08-11T18:07:25.593600Z`. Corrected r6 has not started. Archive/rclone
remains externally deferred and untouched.

## Current continuation update — PR #156 timestamp projection

PR #156 merged the Phase-3 durable sample projection at
`85724aa5f3dece9ef7eb6f51a455d9ef03f6e871`. Future roots use code identity
`f9f8c20aa33db840f1a930cc7a04f56b1c06b4a3a382130503e42462fa7e27c1` and
explicitly persist the latest provider event timestamp, latest local receipt
timestamp, and provider timestamp count for every source/symbol sample. The
change is `IMPLEMENTED / TESTED`; no Phase-3 admission state changed.

At `2026-08-11T11:22:33Z`, r5 remained active at 528 samples with no terminal
sample and target `2026-08-11T12:35:59.156509Z`. Model stability PID `70598`
remained untouched at 191 cycles with terminal target
`2026-08-11T18:07:25.593600Z`. Corrected r6 has not started. Archive/rclone
remains externally deferred and untouched.

## Current continuation update — PR #154 provider freshness evidence

PR #154 merged the Phase-3 provider-event freshness propagation fix at
`c1444364148be231585a96ced91ace223a8f989a`. Future durable source roots use
code identity
`55562365731ff8e079d3b28cdb283464134c164b54c48a35351bbea2ef3a4d47` and record
the freshness-age difference between independent sources when both provide
usable event timestamps. Missing timestamps remain unmeasured rather than
being replaced by local time. The change is `IMPLEMENTED / TESTED`; focused
Phase-3 coverage passed 33 tests, full pytest passed 650 tests, and no Phase-3
or later admission gate changed.

Read-only inspection at `2026-08-11T11:09:45Z` found r5 PID `46864` and its
sidecar PID `47392` still running with exact prior identities; the r5 root had
486 samples, no terminal sample, and target
`2026-08-11T12:35:59.156509Z`. Model stability PID `70598` remained untouched
at 188 cycles, with latest sample `2026-08-11T11:04:52.237058Z` and terminal
target `2026-08-11T18:07:25.593600Z`. Corrected-code r6 has not started.
Archive/rclone remains externally deferred and untouched.

## Current continuation update — Phase-4 offline measurement boundary

PR #152 adds the offline, fail-closed
[`scripts/run_phase4_paper_utility.py`](../../scripts/run_phase4_paper_utility.py)
runner and its
[`phase4-paper-utility.md`](../runbooks/phase4-paper-utility.md) runbook. The
runner requires a currently valid passed Phase-3 `PhaseGateRecord` and strict
typed observations/predictions, then writes immutable
`measured_pending_review` evidence. It cannot load credentials or weights,
make network calls, create a gate record, promote a model, open Phase-4
admission, or submit an order. No real Phase-4 measurement has been produced;
Phase 3 remains unadmitted.

The `2026-08-11T10:48:08Z` read-only checkpoint found model PID `70598`
running at cycle 184 and the preserved r5 public-data root running at 414
samples with no terminal marker. Their exact targets remain
`2026-08-11T18:07:25.593600Z` and `2026-08-11T12:35:59.156509Z`; no process or
evidence root was touched. PR #152 verification passed full pytest `649`
tests with 28 warnings, all eleven acceptance suites
`133/152/126/98/27/34/10/11/27/18/5`, Ruff, format, compileall, lock, dashboard,
diff, tracked-secret, and tracked-weight checks.

## Current continuation observation — protected timed roots

At `2026-08-11T09:54:45Z`, PID `70598` remained `running` with 175 passing
cycles and latest sample `2026-08-11T09:54:45.558492Z`; the 24-hour target is
`2026-08-11T18:07:25.593600Z`. The terminal sample and summary do not yet
exist, so Phase-0 remains `PENDING_STABILITY`.

At `2026-08-11T10:13:34Z`, the preserved Phase-3 r5 root had 306 samples and
48 health transitions, remained `running`, and had no terminal summary. Its
target is `2026-08-11T12:35:59.156509Z`. It remains immutable under runner
identity `f90489cf21267a748514db7ae3c72d86835044b29771d2af87dbde321511a8b8`;
Phase-3 admission remains closed pending terminal review and a fresh
corrected-code measurement if required.

## Current continuation update — provider-clock confidence hardening

PR #148 merged the Phase-3 public-data safety patch at
`3f7bfa26f0db1f15680576d09e0246525f3db8fd`. The current runner identity is
`9fc1875357437df27dfe3d0ae3a64c7e6ec957c6ba770c0569197281322ee684`; it now
propagates the measured provider server-time result into cross-source quote
confidence. Missing or out-of-policy clock evidence produces severe
fail-closed disagreement and no-trade abstention. This is
`IMPLEMENTED / TESTED` only. The active r5 root still uses its immutable
earlier identity and remains pending terminal review; no external gate was
opened.

## Current continuation update — offline model-stability validator

PR #145 merged `scripts/validate_model_stability.py` at
`f8802a8a5e4b1d605b07843e27a0d19a28d7e55f`. The validator independently checks
the immutable model cycle chain, exact terminal duration, recomputed summary,
and checkpoint/runtime admission identities, then writes a separate review
artifact with truthful per-role results. It does not alter PID `70598`, its
root, or the Phase-0 gate. Phase-0 remains `PENDING_STABILITY`; Phase-0
acceptance passed `133` tests.

## Current continuation update — Phase-3 non-negative age metrics

PR #143 merged the Phase-3 reporting fix at
`3404a0b649eeff960de0dced95efe5f7c1593bea`. Future durable roots use code
identity
`30d9fb147e6ce4a7204aaa0f2867d8c8e8e5200ec2d7a34ff2c3e037100d36eb`; signed
future-event counts remain visible as degraded clock evidence, while persisted
age durations are never negative. The active r5 root remains immutable under
its earlier code identity and needs a fresh corrected-code window after
terminal review. This is tested implementation evidence only; no gate state
changed. Full pytest passed `640` tests and the focused Phase-3 suite passed
`72`.

## Current continuation update — Phase-3 measurement boundary

PR #140 merged into main at `335114ba73156cb75e44465a4d21ff27f86299e1` with
runner code identity
`17bed912495868062c6a7a79e515d5a29a8b65b40cf138b8845e837ba3ec280d`. The
Binance public-data collector now records the end of the measured feed window
before asynchronous WebSocket close cleanup and uses that boundary for source
freshness; the later teardown timestamp remains separately recorded. This
prevents local close-time latency from being misclassified as provider staleness
without changing source identity, failover, execution isolation, or the
fail-closed policy. The no-network regression and full local verification pass.
The active r5 root remains immutable under its earlier code identity and was not
restarted or rewritten; no Phase-3 admission state changed. A fresh external
qualification root is required to measure this implementation.

## Current continuation update — r4 terminal review and r5 active root

The immutable r4 four-hour root
`artifacts/phase3/public-market-data-durable/20260811T042355Z-four-hour-r4-fixed`
completed at `2026-08-11T08:24:45.638125Z` with 810 samples and state
`multi_hour_window_complete`, but no terminal marker because its recorded
runner predates that boundary. Summary SHA-256:
`53b1b77192dc77360b63b12208a445cc889c6bd0ff570fe4bd08ef37d8753fe2`.
Its resource sidecar summary SHA-256 is
`75cc73ca44400d59df9f28037d5037ff8ca3c456c459f7d5e34ffe06e3168d47`; offline
chain validation found an invalid final sparse exit-observation hash and
`process:FileNotFoundError`. This is preserved as a quarantined operational
incident, not repaired in place.

PR #138 merged the sealing regression fix at
`1335bfabe93bdd990f9512430ae843a9795a7ebf`. A fresh four-hour root is active
under PID `46864` at
`artifacts/phase3/public-market-data-durable/20260811T083600Z-four-hour-r5-reconnect-hashfixed`
with current runner code identity
`f90489cf21267a748514db7ae3c72d86835044b29771d2af87dbde321511a8b8`; its
sidecar is PID `47392` under the matching `...-v2` resource-monitor root.
The first real cycle contains BTC/ETH public data with valid snapshot/replay
and remains fail-closed under the existing health policy. Phase-3 admission is
still pending.

## Current continuation update — bounded Binance public-data reconnect

PR #136 merged at `350d6b55ac36251750e0459dc4e24b3507ca865c`. Future durable
Phase-3 roots bind to runner code identity
`f90489cf21267a748514db7ae3c72d86835044b29771d2af87dbde321511a8b8` and make
one bounded second Binance public WSS attempt after a failed first-message or
snapshot window. The evidence retains both attempts, records reconnect counts,
and rebuilds a recovered local book only from the latest successful provider
snapshot and its own updates. This is `IMPLEMENTED / TESTED`; it does not
promote Phase 3 or change the active r4 root, which was launched under the
earlier runner identity.

## Current continuation update — Binance provider read-only recovery

PR #128 merged at `aa4cdcb86a9bd0c1ca749f0ded5524b8cb842c9c`; PR #133 is the
current executable anchor `083798403323e18f2cc6577103d7b81c36454279`, with
subsequent documentation-only follow-ups. The provider-specific Binance
recovery qualification uses only the scoped `PAPER_VENUE` resolver and the
existing Binance Spot Testnet transport. It activated a non-secret immutable
configuration revision, rolled back to the original bundle, reopened the
active pointer in a fresh subprocess, and repeated the authenticated read
contract. It never submitted, canceled, transferred, withdrew, or mutated OMS
state.

The real report is
`artifacts/phase1/binance-spot-testnet/recovery/20260811T064829.840702Z/binance-spot-testnet-recovery.json`
with SHA-256
`acf025287f717277552e3744b059dab3b2c1e35bda16f7c3db8d9eafcbe62e83`. It
passed with provider-truth `BTCUSDT`/`ETHUSDT`, 18 total read-only calls,
configuration hash
`b41638ffc13149796f29676826b54097d2e7c417d9e4b1ff4d72be6d12f87286`, and
matching initial/restored bundle hash
`0a44fe86c6cd7a65c316886f93848147aa3b75fd3a1eb3c31ae2579eaf7dc691`.
The state is `EXTERNALLY MEASURED / PROVIDER_READ_ONLY_RESTART_AND_CONFIG_ROLLBACK_MEASURED`
with `admission=NOT_ADMITTED`; full provider deployment rollback, open-order
recovery, Bronze rebuild, archive restore, and later gates remain pending.
Locked verification for the merged runtime work passed full pytest `634 passed`
with 28 warnings and all eleven acceptance suites
`129/152/126/90/24/34/10/11/27/18/5`; Ruff, format, lock, compilation,
dashboard build, diff, tracked-secret, and tracked-weight checks also passed.

PR #133 then fixed direct execution of the offline Phase-3 admission evaluator
and added a zero-network subprocess help regression. The executable main
anchor is now `083798403323e18f2cc6577103d7b81c36454279`; no admission logic or
evidence root changed. Locked verification passed full pytest `635 passed`
with 28 warnings and acceptance suites
`129/152/126/91/24/34/10/11/27/18/5`; all repository quality checks passed.
The fixed evaluator also produced the immutable offline recheck
`artifacts/phase3/public-market-data-admission/20260811T072500Z-two-hour-r3-entrypoint-recheck/phase3-admission-evaluation.json`
with SHA-256
`8c308ec39497ef962ea9dcb8fbbea611797bb2f0a488d08585923ae2fe7d131f`;
it remains pending with the existing three blockers and
`phase3_admission=false`.

## Current active timed roots

The selected-model stability root
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-terminal-sample-20260810-r3`
remains untouched under PID `70598`. Its config started at
`2026-08-10T18:07:25.593600Z`; the latest read-only status had 144 passing
cycles at `2026-08-11T07:04:06.519724Z`, and no terminal `summary.json` exists.
It remains `PENDING_STABILITY`.

The independent Phase-3 root
`artifacts/phase3/public-market-data-durable/20260811T042355Z-four-hour-r4-fixed`
remains untouched under PID `87421` toward
`2026-08-11T08:24:40.271709Z`; its read-only status had 570 samples, 2,126
valid events, 41 successful connections, 529 disconnects, 177 snapshot
recovery attempts, and `phase3_admission_opened=false` at
`2026-08-11T07:05:35.082784Z`. Its resource sidecar remains PID `88019`.
The root is still running and must be judged only from its own terminal
evidence.

## Current continuation update — Phase-3 source identity integrity

Candidate commit `4abf2ce` hardens `SourceHealthLedger`: a source/symbol stream
must retain its provider identity and endpoint, and each transition must declare
the state recorded immediately before it. Focused Phase-3 coverage passes `64`
tests with one FastAPI-dependent dashboard test skipped only because the default
`.venv` does not contain FastAPI. The active four-hour r4 process (PID `87421`),
its resource sidecar (PID `88019`), and selected-model stability process (PID
`70598`) were read-only inspected and not changed. No external or timed gate was
opened; Phase-3 remains pending terminal operational evidence.

## Current continuation update — post-PR #125 anchor

Clean `main` is now `3d3242cd07d55b2099b247b1d593a1701685f829` after PR #125.
The source-health identity/state-chain enforcement is merged and verified; it
does not alter the in-flight evidence roots. At the latest read-only check,
selected-model r3 PID `70598` remained running at cycle `137`, while Phase-3 r4
PID `87421` remained running at cycle `73` with `438` samples toward its
`2026-08-11T08:24:40.271709Z` terminal sample. Resource sidecar PID `88019`
remained active. No summary, terminal marker, or admission record exists yet.

## Current continuation update — Phase-3 resumable configuration bounds

Candidate commit `49b3283` closes a restart-integrity gap: the durable runner
now rejects a resumed root when its persisted `max_cycles` differs, and a
no-network test proves same-configuration hydration does not duplicate
append-only samples or health transitions. The focused Phase-3 suite passes
`66` tests. This does not alter the active r4 root or open any external/timed
gate.

## Current continuation update — post-PR #120 Phase-3 review evidence

Current clean `main` is `22370e95a85b0cffbf104e867ac59dee5ac4c2f6` after PR #122;
the source implementation anchor remains PR #120.
The complete Phase-3 acceptance coverage correction is merged; all eleven
acceptance suites remain green at `129/152/126/87/24/34/10/11/27/18/5`, and
locked full pytest remains `626 passed` with 28 warnings.

The hardened validator was rerun offline against the immutable two-hour r3 root
at `artifacts/phase3/public-market-data-durable/20260811T011500Z-two-hour-r3`.
The fresh report is
`artifacts/phase3/public-market-data-validation/20260811T060000Z-two-hour-r3-v3/phase3-qualification-validation.json`
with SHA-256
`40b08077112092df4531175063d8c514ab58a65d31c317bb562e0d14ad8f1753`.
It is `PASS_FOR_REVIEW`, has no validator issues, and records 378 samples,
126 fail-closed selections, zero silent substitutions, and no failure-label
fields because the immutable r3 runner predates that projection.

The corresponding fresh offline admission review is
`artifacts/phase3/public-market-data-admission/20260811T060000Z-two-hour-r3-v3/phase3-admission-evaluation.json`
with SHA-256
`26ae8d2e7a209b71ce36fb1707a3183dff0840f14220d7df617874a1e8a80a26`.
It remains `PENDING_EXTERNAL_EVIDENCE` with `phase3_admission=false`; its
blockers are the pre-terminal-marker qualification window, absence of a healthy
BTC/ETH primary, and primary snapshot/sequence/replay failure. No admission
was opened.

The active four-hour r4 public-data process remains PID `87421` with resource
sidecar PID `88019`; the selected-model stability process remains PID `70598`.
Both are untouched and must be evaluated only from their own immutable terminal
evidence. Archive/rclone remains externally deferred.

## Current continuation update — active Phase-3 r4 window

Read-only observation at `2026-08-11T06:11:35Z` confirms that the active
four-hour root
`artifacts/phase3/public-market-data-durable/20260811T042355Z-four-hour-r4-fixed`
is still running under PID `87421`, with target end
`2026-08-11T08:24:40.271709Z`. Its recorded code identity is
`c45b6e6ae3417cb7555d726c819a7835b05e9b76d3c58fe7c99c4de0e0e4795b`.
It has 384 samples, 384 connection attempts and disconnects, 128 snapshot
recovery attempts, zero successful connections, zero valid events, and all six
BTC/ETH source pairs are fail-closed (`DISCONNECTED` or `QUARANTINED`). This is
an in-flight operational failure observation, not a terminal qualification or
Phase-3 admission.

The separate sidecar
`artifacts/phase3/public-market-data-resource-monitor/20260811T042355Z-four-hour-r4-fixed-v2`
is still running under PID `88019`; its latest observation at
`2026-08-11T06:11:27.619492Z` recorded 239.37890625 MiB RSS, 1.8% CPU, four
file descriptors, zero internet connections, and no resource error. Neither
process has been restarted or modified.

## Current continuation update — Phase-4 utility preparation boundary

The Phase-4 preparation work in PR #114 is based on clean-main anchor
`dea0d4e832143d9ae1ab6515a255e25ee1377b3f`. It adds the strict offline
[`src/advisorai/phase4/paper_utility.py`](../../src/advisorai/phase4/paper_utility.py)
contract and
[`scripts/prepare_phase4_utility_evaluation.py`](../../scripts/prepare_phase4_utility_evaluation.py).
The boundary requires an immutable Phase-3 gate hash and `phase3_admitted=true`
observations before measuring utility; it records directional accuracy,
interval/confidence calibration, regime slices, turnover, spread/slippage,
fee-schedule cost, net utility, and incremental utility against the current
mandatory baseline set (`naive`, `drift`, `seasonal-7`, `linear`, `lightgbm`).

The preparation manifest is
`artifacts/phase4/utility-evaluation-preparation/20260811T051344.190783212Z-offline-contract-v1/phase4-utility-preparation.json`
with SHA-256
`620f2ce32bb19aed8ce64ed0c12cddd4e0684db9f5b78add11e5b8ce6445456b`.
Its state is `ready_for_admitted_input`; `phase4_admission_opened=false`.
It made no network calls, loaded no credentials or model weights, created no
gate record, and grants no model, dashboard, or research order authority.
Real Phase-4 utility remains `PENDING_STABILITY / PENDING_EXTERNAL_EVIDENCE`
until Phase 0 and Phase 3 are genuinely admitted and real paper observations
exist. Locked verification for this work package passed full pytest `622
passed` with 28 warnings, the Phase-4/model suite `24 passed`, and the focused
utility tests `5 passed`.

## Current continuation update — Phase-3 failure-class evidence projection

PR #116 makes the durable Phase-3 runner promote only sanitized exception-class and
failure-layer identifiers from its REST/WebSocket collectors into each
source/symbol sample, summary bucket, and read-only dashboard/API snapshot. It
does not copy provider response bodies, headers, exception messages, or
credentials into the diagnostic fields. The focused regression coverage passes
`14` tests. Existing roots are immutable: the active four-hour r4 process PID
`87421` was launched with the earlier code identity and its samples remain
unchanged; their failure fields are absent because that version predates this
projection. Future roots will preserve the failure classification required for
Phase-3 review. This improves evidence completeness only; it does not open
Phase-3 admission or alter fail-closed source selection.

Locked repository verification for this continuation passed full pytest `624
passed` with 28 warnings and all eleven acceptance suites with results
`129/152/126/69/24/34/10/11/27/18/5`. Ruff, repository format, `uv lock
--check`, compilation, dashboard build, diff hygiene, tracked-secret, and
tracked-weight checks also passed. These are implementation checks only; the
active timed Phase-0 root and Phase-3 external admission remain pending.
The machine-readable model roster now points to the active r3 evidence root;
this metadata correction did not touch PID `70598` or its append-only files.

The Phase-3 validator now checks optional sanitized failure labels and reports
their coverage while preserving compatibility with older immutable roots. The
acceptance runner now includes every test under `tests/phase3` rather than the
previous incomplete explicit subset. Post-#119 verification passed full pytest
`626 passed` with 28 warnings and acceptance suites
`129/152/126/87/24/34/10/11/27/18/5`; no external gate was opened.

## Historical continuation update — terminal Phase-3 sample boundary

At the preceding checkpoint, clean `main` was
`647cb3a65b19ed088fda9ff1e86d6a25ae6139aa` after PRs #109, #110, and #112. PR #110
fixes the durable Phase-3 runner boundary exposed by the r3 review: future
windows collect one explicit cycle starting at or after the configured target,
mark its records `terminal_sample=true`, and publish
`terminal_sample_count` in the summary. The active r4 process was launched
before this fix with its recorded code hash and remains untouched; its evidence
will be judged as recorded, not retroactively upgraded.

PR #112 makes the offline evaluator require that explicit terminal marker, so
timestamp proximity alone cannot qualify a pre-fix root.

The post-PR #112 verification passed full pytest `617 passed` and all eleven
acceptance suites with results
`128/152/126/68/19/34/10/11/27/18/5`. Ruff, repository format, `uv lock
--check`, compilation, dashboard build, diff hygiene, tracked-secret, and
tracked-weight checks also passed. PID `70598` remains untouched, and
archive/rclone remains externally deferred and untouched.

## Current continuation update — Phase-3 admission review boundary

Current clean-main anchor before this work package was
`c14287ba4b84becf0356a9a36dc79c8c683791f0` after PR #108. The new offline
[`scripts/evaluate_phase3_admission.py`](../../scripts/evaluate_phase3_admission.py)
and focused
[`tests/phase3/test_phase3_admission.py`](../../tests/phase3/test_phase3_admission.py)
make the Phase-3 review boundary explicit without opening the gate. The
evaluator performs no network calls, does not mutate qualification roots, and
cannot represent a formal admission record. It checks timestamp-derived
window duration and terminal-sample presence, public/read-only separation,
reviewed source identity, all-cycle primary continuity, fail-closed source
selection/disagreement behavior, and a completed error-free resource sidecar.

The completed r3 root was evaluated at
`artifacts/phase3/public-market-data-admission/20260811T043711Z-two-hour-r3-v2/phase3-admission-evaluation.json`
with SHA-256
`cbb8ec53d793887f17ebeccab8db33a52051082cdd989ff780b7a5f854cf0c1b`.
Recommendation is `PENDING_EXTERNAL_EVIDENCE`; blockers are
`qualification_window_incomplete`, `no_healthy_primary_source_for_btc_eth`,
and `primary_snapshot_sequence_or_replay_failure`. The first blocker records
that the final sample preceded the target despite post-target process
finalization; no elapsed-time or health policy was relaxed.

An independent four-hour public-data qualification remains active under PID
`87421` at
`artifacts/phase3/public-market-data-durable/20260811T042355Z-four-hour-r4-fixed`
until `2026-08-11T08:24:40.271709Z`; its read-only OS resource sidecar is PID
`88019` at
`artifacts/phase3/public-market-data-resource-monitor/20260811T042355Z-four-hour-r4-fixed-v2`.
The selected-model stability PID `70598` remains untouched. Archive/rclone is
externally deferred and was not touched.

## Current continuation update — durable Phase-7 runner boundary

The Phase-7 implementation now includes
[`src/advisorai/soak/durable.py`](../../src/advisorai/soak/durable.py), a
restartable evidence runner that binds code/configuration/policy/model/source/
venue hashes, serializes one owner, persists fsync'd hash-chained samples, and
maintains an atomic PID/heartbeat status file. It refuses non-paper
environments, requires a real terminal sample at or beyond the configured
60-calendar-day boundary, and cannot represent Phase-7 admission. Bounded
resume/tamper/failure tests pass in
[`tests/recovery/test_durable_soak.py`](../../tests/recovery/test_durable_soak.py).
No real soak root was launched; Phase 0–6 admission prerequisites remain open.

## Current continuation update — completed Phase-3 qualification validation

PRs #86–#105 are merged on clean main
`7d68304320107c9f9382a48173193988387707f8`. PR #103 adds the offline validator
for the durable Phase-3 qualification root. The validator report is
`artifacts/phase3/public-market-data-validation/20260811T011500Z-two-hour-r3-v2/phase3-qualification-validation.json`
with SHA-256
`efa926a1f5264caf5fb5bdcfd8ca268d77f6d98aeb2d5504cbe5a90484a3b7ca`; its
state is `PASS_FOR_REVIEW`, `qualification_state=evidence_for_review_only`,
`phase3_admission=false`, and `issues=[]`.

The corrected Phase-3 root
`artifacts/phase3/public-market-data-durable/20260811T011500Z-two-hour-r3`
completed its two-hour target at `2026-08-11T03:14:39.940009Z` after 63 cycles
and 378 samples across six source/symbol pairs. Its config, status, summary,
and heartbeat SHA-256 values are respectively
`eb09ac0aa008c5a42c7e318178c79421bdf4d471b5649ddf65baa50a59f12398`,
`df8a7aa57aa95205636ce0e800882f6ccca0647b386a29488c83b7bba97ed5da`,
`eb33cb5939feb5126bef3eff210c3710a95d6fbf3d85b3433bc2ad024a191ed7`, and
`5d44ef77d3bf459f75c8141c53dbb45e6275489399d42616a1ad20ddd1fcb66`.
The run recorded maximum event age `17.584741s`, p95 event age `2.254148s`,
9.2593% downtime, 35 disconnects, 25 reconnects, 252 resubscriptions, 126
stale intervals, three snapshot-recovery attempts, 20,744 valid events, one
out-of-order event, zero sequence gaps, and zero duplicates. Final source
states were Binance BTC/ETH `STALE`, Coinbase BTC/ETH `QUARANTINED`, and
Deribit BTC/ETH `DEGRADED`. All 126 source selections failed closed, silent
substitution remained zero, disagreement was normal 104 times and severe 22
times, and three replay failures were preserved. This is real operational
evidence of deterministic safety behavior, not Phase-3 admission.

The separate corrected v2 OS-resource sidecar completed at
`artifacts/phase3/public-market-data-resource-monitor/20260811T025102Z-pid13339-v2`
with config/status/summary/observation SHA-256 values
`3202ad6c45f750a9b1c250336a0d7819cdcfa78486a6ee5bd78d645c544d3e08`,
`d8766963d45f6f0e4b49ff84205b8c4fdc02c318ee35b07eb4e7a1ea34a5371a`,
`42203ff04e875b3e1bc13a0c35dae9daa9a72e1c8be3e85892d1ccb3eeed7bbd`, and
`ee472ad80818389f359c783b370518badd1fc92aff2e09d4477ce648aa1d39bf`.
It reached `deadline_reached` with 32 observations, no resource errors, peak
RSS 360.36 MiB, peak VMS 777.59 MiB, peak CPU 2.4%, eight threads, 17 file
descriptors, four internet connections, and 573 target-root files. The first
v1 sidecar remains preserved as failed hash evidence; neither sidecar modified
the qualification root. PID `13339` and its sidecar are no longer running.

PID `70598` remains the untouched selected-model stability process at
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-terminal-sample-20260810-r3`.
At a read-only inspection it had sequence 107 at `2026-08-11T03:47:10.345140Z`
with record SHA-256
`c3e9e65afe59a78c80687ca19243e28cbf70f227131e4f207c1a05c8bd34b02f`; the
24-hour gate remains `PENDING_STABILITY`, and this is not the terminal sample.
It has not been stopped, restarted, modified, or concatenated with another
root.

Archive/rclone remains externally deferred and was not touched. No Phase-4–7
admission is opened from this evidence; the next legal gate is the genuine
Phase-0 terminal sample, followed by sufficient admitted Phase-3 evidence.

### Latest Phase-3 availability recheck

An independent credential-free one-cycle recheck at
`artifacts/phase3/public-market-data-durable/20260811T034114Z-one-cycle-recheck`
made six public connections, received 503 valid events, made no credentialed
or order calls, and ended `evidence_for_review_only` with
`phase3_admission_opened=false`. Its config/status/summary/heartbeat SHA-256
values are respectively
`077317f1b764db41b9bd157b7129289d6b781e20cd86cebf8112498f9cf66711`,
`187730cb97e522ecede7eaa9c6315ad84fc27301e1f82dd595e9e8ff7f6d307c`,
`698ad40af908757a398d19c6df83e4bfc50209bca541fe8b3acd6c314d6eff1e`, and
`2e0ac99f11b341cf9610a9daed84a85a5c89a25dd1d9f1d75d9072930ec9924b`.
Binance BTC/ETH again ended `STALE` with last-event ages `5.096588s` and
`5.011760s` against the immutable 5-second policy, despite adjusted event-age
maxima below zero; Coinbase remained `QUARANTINED`, Deribit `DEGRADED`, and no
source substitution or write occurred. This corroborates the full-window
blocker and does not open Phase 3.

## Prior continuation update — durable Phase-3 source qualification

PRs #89–#101 are merged on clean main
`af7a31b95d48545ac62a9b7ac54bd59ca42138dd`. PRs #89–#94 add the restartable
append-only runner, deterministic source-health/failover/recovery controls, a
read-only dashboard projection, bounded Binance recovery snapshots, concurrent
BTC/ETH collection, and accurate disconnect/reconnect accounting. Public
connectors load no credentials and have no order/write method; PRs #95–#96
refresh the checkpoint and verification records only; PR #98 adds the separate
OS-resource evidence monitor and PR #101 fixes its WSL process identity guard.

The original two-hour root
`artifacts/phase3/public-market-data-durable/20260810T231500Z-two-hour-r2`
completed at `2026-08-11T01:13:21.437160Z` with summary SHA-256
`96aac309e23df24e090b97a99127b33d4dbb90e9b593cf76d909ef43e65f0283`.
Independent validation reloaded all five append-only logs, verified 336 samples
across 56 cycles, and passed the deterministic gap/recovery drills. Because
that root used the pre-fix sequential symbol collection and metrics, its
observed Binance BTC/ETH health remained fail-closed and its result is
`evidence_for_review_only`; it did not open Phase-3 admission.

A fresh corrected two-hour qualification is now active under PID `13339` at
`artifacts/phase3/public-market-data-durable/20260811T011500Z-two-hour-r3`.
Its immutable config records code SHA-256
`c45b6e6ae3417cb7555d726c819a7835b05e9b76d3c58fe7c99c4de0e0e4795b`, bounded
Binance snapshot limit `100`, `credentials_loaded=false`, and
`order_writes_attempted=false`; it started at `2026-08-11T01:14:37.205719Z`
and targets `2026-08-11T03:14:37.205719Z`. Its first concurrent Binance sample
records zero disconnects but remains fail-closed on measured stale age and
degraded clock confidence. This is `IMPLEMENTED / TESTED / EXTERNALLY MEASURED
/ RUNNING`, not Phase-3 admission.

The first v1 systemd sidecar attempt is preserved at
`artifacts/phase3/public-market-data-resource-monitor/20260811T023624Z-pid13339-systemd`;
its datetime hash canonicalization failed reload validation and it is not used
as a pass. The corrected v2 sidecar observes PID `13339` without modifying the
qualification root at
`artifacts/phase3/public-market-data-resource-monitor/20260811T025102Z-pid13339-v2`
with config SHA-256 `3202ad6c45f750a9b1c250336a0d7819cdcfa78486a6ee5bd78d645c544d3e08`;
the service is `advisorai-phase3-resource-monitor-20260811T025103Z-v2.service`.
It records sanitized RSS/CPU/thread/fd/socket and target-root growth metrics;
credentials and order writes remain false. This is resource evidence, not an
admission record.

PID `70598` remains the untouched selected-model stability process. Its latest
read-only sample was sequence 81 at `2026-08-11T01:26:03.661578Z`, record
SHA-256 `cd5525a4c0fe993999708fa10d0736623045604765e025a43e169340610c89fe`;
the 24-hour gate remains `PENDING_STABILITY`.

The phase table that follows is a historical implementation/admission
snapshot under the prior plan. Its 24-hour and 60-day requirement cells are
preserved as recorded and superseded as current workstation planning policy by
the 2026-09-30 addendum above.
The row stating that Alpha Team implementation was plan-only is also an as-of
checkpoint, not a current dependency rule: quarantined Research Brain/Alpha
Team implementation may begin before Phase 7.

| Phase | Implementation | Automated evidence | Gate status |
|---|---|---|---|
| 0 | Harness, ports, policy-enforced model gateway, exact model acquisition, isolated/attested local runtimes, real public-data local bake-off, role roster, append-only stability runner, durable Phase-0 gate records, and scoped two-provider rclone-crypt qualification runner | `tests/phase0`, gateway/port tests, immutable local bake-off reports, component drill, isolated DuckLake comparison, pinned external Hermes review, exact-route stability runner, `tests/expansion/test_rclone.py`, `tests/config/test_secrets.py`, `tests/phase0/test_rclone_qualification.py` | Latest local component probe passed in `artifacts/phase0/component-bakeoff/20260810T000406.852454Z/phase0-component-bakeoff.json` with SHA-256 `6914b9e1ba508777a3c3edd47433c5a340be06f73857ae600b84c68510fdf4b7`; DuckLake was measured and rejected; the upstream Hermes runtime was reviewed in a disposable namespace with a synthetic route; DigitalOcean replacement roots `20260810T034500Z` and corrected `20260810T053600Z` are quarantined after immutable external route failures (HTTP 429/shared-pool capacity and deadline exhaustion); the selected local roles are now bound to the 24-hour r3 terminal review (`1a6ab92c4f28d456776eac0c89ab099b0c1ef579c729fa8e458e4d5192b06949`), while the latest real archive root measured independent A/B crypt restores and equal hashes but Provider B raw recursive enumeration failed, so overall Phase-0 admission remains closed |
| 1 | Contracts, PIT lake, DuckDB/Polars query, ledgers, typed V3-Core YAML admission, config rollback, resources, traces, FTS5-first memory with optional deterministic hashing recall, durable flows/incidents, and explicit service ownership/mode boundaries | contracts/data/config/recovery/resource/orchestration/memory/service tests plus the local rebuild drill | Local rollback/Bronze rebuild evidence passed in `artifacts/phase1/local-rebuild/20260808T024709.706561Z/phase1-local-rebuild.json`; provider-specific paper deployment rollback remains external |
| 1 provider recovery | Scoped Binance Spot Testnet read-only restart/configuration rollback qualification | `scripts/qualify_binance_spot_testnet_recovery.py`, `tests/recovery/test_binance_readonly_recovery.py`, `tests/recovery/test_config_bundles.py`, `tests/integrations/test_binance_spot.py` | Real report `artifacts/phase1/binance-spot-testnet/recovery/20260811T064829.840702Z/binance-spot-testnet-recovery.json` (SHA-256 `acf025287f717277552e3744b059dab3b2c1e35bda16f7c3db8d9eafcbe62e83`) passed two authenticated read projections, immutable bundle rollback/reopen, and fresh subprocess hydration with 18 read-only calls and zero writes | EXTERNALLY MEASURED / PARTIAL / NOT ADMITTED; full paper deployment rollback, open-order/in-flight recovery, Bronze rebuild, and archive restore remain pending |
| 2 | Paper event spool/replay, typed native market events, account and margin/borrow/FX/corporate-action accounting, durable-first account/OMS retries, signed target constraints, combined-state-hash RiskKernel/OMS binding, paper/native testnet boundary with read-only account projection, venue-projection reconciliation, TCA, cadence-gated runtime admission, Coinbase Exchange Sandbox-specific CB-ACCESS signer/schema transport, and Binance Spot Testnet-specific HMAC/schema transport | `tests/execution`, `tests/integrations`, `tests/runtime`, `tests/integrations/test_coinbase_exchange.py`, `tests/integrations/test_binance_spot.py`, `tests/integrations/test_binance_spot_lifecycle.py`, `tests/integrations/test_paper_venue_bakeoff.py`, `scripts/qualify_paper_venue_candidates.py`, `scripts/qualify_binance_spot_testnet_lifecycle.py` | Coinbase real smoke remains partial: `ETH-USD` was absent and fills returned sanitized HTTP 401. Binance authenticated read-only evidence passed all required operations and one supervised fake-funds `LIMIT_MAKER` lifecycle passed through RiskKernel → OMS → provider transport → reconciliation. The real path observed no fill, so fill ingestion is fixture-tested and the measured lifecycle is qualified for the no-fill/cancel path; Phase 0 stability, longer source operation, and later paper/soak gates remain open. Nautilus remains Phase 0 governed despite being installed and locally tested |
| 3 | Native/Deribit/RSS/GDELT/official-vintage parsers, raw-first REST/WSS replay, typed trade/book/bar/funding/open-interest normalization, origin/revision/availability, quality monitor, and bounded real-source qualification runners with freshness measurement | `tests/data`, `tests/phase3/test_source_qualification.py`, `tests/phase3/test_coinbase_wss_qualification.py`, `tests/phase3/test_coinbase_level2_qualification.py`, `scripts/qualify_phase3_sources.py`, `scripts/qualify_phase3_coinbase_wss.py`, `scripts/qualify_phase3_coinbase_level2.py` | Real source evidence is partial: REST replay passed for Coinbase BTC-USD ticker, Deribit BTC index, and SEC official RSS; Coinbase ETH-USD returned 404 and GDELT returned 429. Two real Coinbase Sandbox WSS connections replayed 29 ticker events and 23 heartbeats with freshness passing, but both observed provider sequence gaps. The public `level2_batch` path then delivered one BTC-USD snapshot, 79 updates, and 12 heartbeats; book-state replay matched, validation passed, and freshness passed. The completed durable root below adds two-hour source-health, recovery, disagreement, failover, and resource evidence, but final Binance staleness, Coinbase quarantine, Deribit degradation, replay failures, and severe disagreement keep Phase-3 admission closed |
| 3 current evidence addendum | Binance Spot Testnet raw depth snapshot/update qualifier, WSS layer diagnosis, and reconnect observations | `tests/phase3/test_binance_depth_qualification.py`, `tests/phase3/test_binance_wss_diagnostic.py`, `scripts/qualify_phase3_binance_spot_testnet_depth.py`, `scripts/qualify_phase3_binance_wss_diagnostic.py` | The qualifier now has fixture-tested bounded provider/local clock-offset measurement and retains raw future-event counts. The latest root `artifacts/phase3/binance-spot-testnet-depth/20260810T211531.293435Z/phase3-binance-spot-testnet-depth.json` (SHA-256 `f75f4e25ba48d923df4cba4e29d7ccf4b45e7382a05b5f63bb3a500b8b59fcde`) captured ETH events with live/replay equality, while BTC and other streams failed closed on WSS/runtime or adjusted-future freshness. The layer diagnostic `artifacts/phase3/binance-wss-diagnostic/20260810T203747.511668Z/phase3-binance-wss-diagnostic.json` (SHA-256 `8690b776e6e4237de9f4fe5ff775eb4da1cb7e16efbd11e2c3bd1fd5f2789e1b`) separately proved DNS/TCP/TLS and classified the remaining issue as intermittent connection timeout; it is not labeled provider-unavailable. Phase-3 remains pending longer freshness, recovery, and independent source disagreement |
| 3 public market-data separation | Credential-free public source cards and raw-first source-selection runner | `src/advisorai/collectors/public_market_data.py`, `tests/data/test_public_market_data.py`, `scripts/qualify_phase3_public_market_data.py` | v2 public Binance primary candidate selected from real product/book/trade/server-time/WSS evidence for BTCUSDT and ETHUSDT at `artifacts/phase3/public-market-data-qualification/20260810T211233.301638Z/phase3-public-market-data-qualification.json` (SHA-256 `14df66c9cb142598c0cca98d653af2896bb08c6faea2dc6c7221ed71d5a51c41`). It completed four full read-only windows, two reconnects per symbol, adjusted freshness after clock-offset correction, and real Coinbase-vs-Binance BTC/ETH top-of-book observations. The connector is read-only, credential-free, and separate from execution; Coinbase remains unselected due incomplete product minimum-quantity fields and one adjusted-future session, while Deribit is context-only | EXTERNALLY MEASURED / PARTIAL / PENDING_EXTERNAL_EVIDENCE; no continuous source admission is claimed |
| 3 durable qualification | Restartable append-only runner, typed source-health state machine, provider-truth recovery, disagreement policy, explicit failover/fail-closed selection, read-only dashboard projection, offline validator, and separate OS-resource sidecar | `scripts/run_phase3_public_data_qualification.py`, `scripts/validate_phase3_public_data_qualification.py`, `scripts/monitor_phase3_process_resources.py`, `tests/phase3/test_source_health_controls.py`, `tests/phase3/test_phase3_qualification_validation.py`, `tests/phase3/test_phase3_resource_monitor.py` | Completed root `artifacts/phase3/public-market-data-durable/20260811T011500Z-two-hour-r3` produced 63 cycles/378 samples, 20,744 valid events, 35 disconnects, 25 reconnects, 252 resubscriptions, three snapshot-recovery attempts, zero gaps/duplicates, one out-of-order event, and three replay failures. All 126 selections failed closed with zero silent substitutions; 22 severe disagreement observations and final stale/quarantined/degraded source states were preserved. Validation report `artifacts/phase3/public-market-data-validation/20260811T011500Z-two-hour-r3-v2/phase3-qualification-validation.json` has SHA-256 `efa926a1f5264caf5fb5bdcfd8ca268d77f6d98aeb2d5504cbe5a90484a3b7ca` and is `PASS_FOR_REVIEW`, not admission. Corrected resource sidecar reached `deadline_reached` with no resource errors; its summary SHA-256 is `42203ff04e875b3e1bc13a0c35dae9daa9a72e1c8be3e85892d1ccb3eeed7bbd` | IMPLEMENTED / TESTED / EXTERNALLY MEASURED / QUALIFIED FOR REVIEW / NOT ADMITTED; preserve the immutable roots, keep source fail-closed behavior, and wait for Phase-0 stability plus the remaining Phase-3 admission criteria |
| 3 current availability addendum | Post-change Binance Spot Testnet depth qualifier | `scripts/qualify_phase3_binance_spot_testnet_depth.py` and existing depth tests | The clock-offset and fault-drill code remains fixture-tested | Post-offset root `artifacts/phase3/binance-spot-testnet-depth/20260810T185425.534127Z/phase3-binance-spot-testnet-depth.json` (SHA-256 `daee289fd1373477c5c22f4b792ff4e07b452c93e4544e21f757dde7080e9831`) used one BTCUSDT and one ETHUSDT connection, failed closed before first message with `WebSocketTransportError`, made zero REST calls, and captured no raw messages; deterministic drills passed | no | provider/runtime WSS availability and longer recovery window remain unmeasured | EXTERNALLY MEASURED / PENDING_EXTERNAL_EVIDENCE | no post-offset live WSS message has been obtained; no freshness or reconnect claim is made | Preserve this root; retry only after availability is reviewed and keep any new run independent |
| 4 | Naive/statistical/LightGBM boundary, isolated ModernFinBERT/MiniLM/DeBERTa and TTM-R2/R3/TSPulse/Chronos/Kronos runtimes, calibration, GPU lease, public walk-forward/finance-sentiment measurements, and evidence-bound roster | `tests/models`, `tests/phase0`, measured local roster | TTM-R2, Finance DeBERTa-v3, and FinBERT-MiniLM have independent 24-hour `QUALIFIED` role reviews bound to the roster; point-in-time paper utility remains a later admission gate |
| 5 | Router, typed roles, bounded adaptive waves, evidence graph, independence gates, DecisionBundle and expiry/cutoff binding | `tests/agents`, `tests/api` | Correlated-evidence and target-only boundaries pass |
| 6 | Portfolio comparisons, risk analytics/stress, validation, attribution incidents | `tests/institutional` | Deterministic controls pass |
| 7 | Soak records/gate, incident-ledger rebuild, and immutable recovery rebuild | `tests/recovery/test_soak.py` | Requires actual 60-day paper operation and restore drills |
| 8 | Hermes policy, bounded isolation runner, enforced child socket/DNS, read-only filesystem, conventional sensitive-path and process-environment metadata policies, common process-spawn denial, sensitive-environment scrubbing, artifact/capability lifecycle and broker, and disposable Docker OS-boundary probe | `tests/capabilities`, `tests/capabilities/test_os_sandbox_probe.py`, immutable active-read capability evidence, and a disposable pinned upstream runtime review | Local Hermes-to-active-read collector lifecycle passed; a real local Docker boundary measured root-identity read-only-root denial, constrained tmpfs write, zero effective capabilities, denied unshare/mount probes, network denial, and bounded process controls at `artifacts/phase8/os-sandbox-probe/20260810T050947.907604Z/phase8-os-sandbox-probe.json` with SHA-256 `1671cd03a821a5751ff046d3732c009cb5a727b6b59d8e1bc89dc829196a7b1a`; universal native syscall/C-extension containment, credential/production-tree isolation, and a real provider route remain unattested; formal Phase-8 admission remains pending behind earlier gates |
| 9 | Vintaged official releases, equity corporate-action/daily-council boundary, challenger registry, browser ladder, archive verification | `tests/expansion` | Requires one-at-a-time live data/challenger evidence |
| 10 | Human approval, bounded live readiness, AI-offline invariant, order guard | `tests/live` | Must remain closed until Phase 7 and explicit human approval pass |
| 0–7 bridge | Typed secret loader/redaction, reviewed connector cards, HTTPS/WSS transport guards, direct typed LLM adapter, durable gateway-call records, generic paper/testnet HMAC venue transport, Coinbase Exchange Sandbox transport, Binance Spot Testnet transport with exact host guard and scoped credential binding, signed open-order reconciliation and provider-specific account/fill/position/balance projection, raw-first native market normalization/replay, cadence-gated closed-cutoff `PaperRuntime` with durable kill-switch/dashboard control hydration and terminal per-order risk rejection, durable resource measurements/leases, refreshing/deduplicated ledger-backed dashboard/config projection, incident/replay/post-horizon scorecards | `tests/config/test_secrets.py`, `tests/integrations`, `tests/integrations/test_binance_spot_lifecycle.py`, `tests/runtime`, `tests/learning`, `tests/resources`, `tests/data/test_market_events.py`, `tests/api/test_dashboard.py` | Local contracts pass. Binance authenticated read-only and one supervised no-fill/cancel paper path are externally measured and qualified; Coinbase evidence remains partial. Continuous source operation, Phase 0 stability, Phase 7 soak, and human decisions remain external |
| Alpha Team extension | Plan-only integration for optional E0-E7 research work | None | E0 and all later gates remain closed; no Alpha Team implementation or admission evidence is claimed |

The current repository therefore has broad executable coverage, but does not claim
Phase 0, Phase 7, or Phase 10 gates without the external evidence explicitly named
above.

## Latest Binance Spot Testnet depth availability evidence

A further bounded 20-second retry at
`artifacts/phase3/binance-spot-testnet-depth/20260810T201946.533716Z/phase3-binance-spot-testnet-depth.json`
failed closed before the first WSS message on all four connections, made zero
REST calls, and passed all deterministic drills. Its immutable evidence
SHA-256 is
`ce402b7bdd67513c90b1cc5bf744d0a8d455a6f1b7f927610a84f997699b8415`.
This confirms provider/runtime unavailability remains the blocker; it is not a
freshness, reconnect, or Phase-3 admission pass.

## Phase-3 WSS layer diagnosis and public market-data separation

The credential-free Binance Testnet layer diagnostic is preserved at
`artifacts/phase3/binance-wss-diagnostic/20260810T203747.511668Z/phase3-binance-wss-diagnostic.json`
with SHA-256
`8690b776e6e4237de9f4fe5ff775eb4da1cb7e16efbd11e2c3bd1fd5f2789e1b`.
DNS, TCP, and TLS passed in the locked transition runtime. Successful direct
BTC/ETH attempts received public messages and valid subscriptions were
acknowledged; BTC reconnect passed, while one ETH connection timed out. The
sanitized classification is `websocket_connection_timeout`, not a generic
provider-unavailable claim. The earlier `.venv` missing-library diagnostic is
separate and immutable.

The corrected depth evidence at
`artifacts/phase3/binance-spot-testnet-depth/20260810T211531.293435Z/phase3-binance-spot-testnet-depth.json`
has SHA-256
`f75f4e25ba48d923df4cba4e29d7ccf4b45e7382a05b5f63bb3a500b8b59fcde`.
An ETH stream was replay-equivalent; BTC and other streams include preserved
WSS/runtime or adjusted-future fail-closed results. This is partial source
evidence only.

The credential-free public market-data bake-off selected Binance public
BTCUSDT/ETHUSDT as the current primary candidate at
`artifacts/phase3/public-market-data-qualification/20260810T211233.301638Z/phase3-public-market-data-qualification.json`
with SHA-256
`14df66c9cb142598c0cca98d653af2896bb08c6faea2dc6c7221ed71d5a51c41`.
It passed public product/filter, book, trade, server-time, four full WSS
windows, two reconnects per symbol, adjusted freshness, and cross-source
top-of-book checks without credentials or write methods. The source card is separate from
Binance Spot Testnet execution. Coinbase public data remains unselected due
incomplete minimum-quantity fields; Deribit remains context-only. Continuous
freshness, recovery, disagreement, and explicit failover evidence remain open.

## Coinbase Exchange Sandbox evidence

The zero-network transition configuration check passes for
`coinbase_exchange_sandbox` at
`https://api-public.sandbox.exchange.coinbase.com` with reviewed host
`api-public.sandbox.exchange.coinbase.com`, configuration hash
`138042cd88c96e9d3079493beee740ba1e96def1ea748c361e51bd8ea88094cf`, and only
the `PAPER_VENUE` credential references bound to the adapter. The current
repository-local secrets inventory is the one used by the real,
provider-specific smoke runner:
[`scripts/smoke_coinbase_exchange_sandbox.py`](../../scripts/smoke_coinbase_exchange_sandbox.py).
No second secrets inventory is required or maintained.

Its latest immutable 2026-08-09 attempt is at
`artifacts/phase2/coinbase-exchange-sandbox/read-only-smoke/20260809T235254.999504Z/coinbase-read-only-smoke.json`
with SHA-256
`79c359996cb8d330739495117730924c13ff29f909359e0c189dfea02498fdc7`. Seven
bounded network calls reached the reviewed host: `/time`, `/products`,
authenticated `/accounts` projections, `/orders`, and a product-filtered
`/fills` read. The returned 13-product catalogue contained `BTC-USD` but not
`ETH-USD`; account, balance, position, and open-order reads passed, while the
BTC-USD fills read returned sanitized HTTP 401. The required symbol and complete
read-only gates therefore failed closed, and no order, cancel, transfer, or
withdrawal was attempted. This is `EXTERNALLY MEASURED /
PENDING_OPERATOR_ACTION`, not venue admission. See the
[`Coinbase Exchange Sandbox runbook`](../runbooks/coinbase-exchange-sandbox.md)
for the exact rerun and next action.

## Binance Spot Testnet candidate evidence

Binance Spot Testnet is the selected BTC/ETH replacement candidate. The
provider-specific adapter is
[`src/advisorai/integrations/binance_spot.py`](../../src/advisorai/integrations/binance_spot.py);
it uses only the `PAPER_VENUE` resolver scope, the exact reviewed testnet REST
host, Binance's HMAC-SHA256 query signing, and the existing `NativeTransport`
boundary. The Coinbase adapter remains preserved and quarantined for the
required V3-Core execution gate; no generic exchange abstraction was added.

The credential-free public qualifier measured Binance server time and live
product truth for both `BTCUSDT` and `ETHUSDT`. Evidence is at
`artifacts/phase2/binance-spot-testnet/public-truth/20260810T165904.357047Z/binance-spot-testnet-public-truth.json`
with SHA-256
`34af4ef5649c0d0b92635507b422d7217c8a83f72156a6e2d99561e6da6d56e6`.
This is `EXTERNALLY MEASURED` public truth only. The fresh authenticated
read-only smoke then passed all required operations at
`artifacts/phase2/binance-spot-testnet/read-only-smoke/20260810T193840.598161Z/binance-spot-testnet-read-only-smoke.json`
with SHA-256
`c365d4042a67214a3ff1fe1f7bdca34f38e46e78bfff920146873e5ab4a80f72` and
configuration hash
`b41638ffc13149796f29676826b54097d2e7c417d9e4b1ff4d72be6d12f87286`.
After the final adapter source was settled, a second read-only-only smoke
passed the same gate at
`artifacts/phase2/binance-spot-testnet/read-only-smoke/20260810T201450.306674Z/binance-spot-testnet-read-only-smoke.json`
with SHA-256
`b3a8b54f446599b50547bab98240db0fe8e1380fd969a6a220fccac1c83fe8e7` and
adapter source SHA-256
`ec3077cc726a045420c714f99c5c2e026351190348fdc9779f96e21cff034e0d`.
It made nine read-only calls and no write; the earlier report remains the
immutable read-only record inspected before the signed lifecycle.
The supervised lifecycle runner then completed one provider-filtered,
minimum-size `LIMIT_MAKER` BTCUSDT order through the deterministic
RiskKernel → OMS chain, one signed submission, one cancellation, authoritative
reconciliation, restart hydration, TCA, and zero unexplained attribution
residuals. Its immutable report is at
`artifacts/phase2/binance-spot-testnet/paper-lifecycle/20260810T195818.312420Z/binance-spot-testnet-paper-lifecycle.json`
with SHA-256
`db52d6a3db56a742eb1b2e4dd47abe5e43884ef768c32d34dac2483f81c33c70`.
No real fill was observed; the fill-ingestion path and non-inducible failure
scenarios remain fixture-tested. This is `EXTERNALLY MEASURED / QUALIFIED /
PENDING_BASE_GATES`, not live admission.

See the [Binance Spot Testnet runbook](../runbooks/binance-spot-testnet.md)
and the [venue selection decision](paper-venue-selection.md). The private
runner takes an explicit `--secrets /mnt/c/projects/advisorai-v3/secrets.env`
path, persists credential reference names only, and cannot fall back to a
production endpoint.

The ordered credential-free candidate comparison is implemented by
[`scripts/qualify_paper_venue_candidates.py`](../../scripts/qualify_paper_venue_candidates.py).
It made no credential reads and no write calls. Binance and Bybit both passed
actual non-production server-time, BTC/ETH product/filter, order-book, and
public-trade checks. The immutable comparison is at
`artifacts/phase2/paper-venue-bakeoff/20260810T190539.057729Z/paper-venue-candidate-bakeoff.json`
with SHA-256
`78d8034c56a1b651da968129e463d73d23745a95565e1d9e80092a0bbd569b3a`.
Bybit is recorded as measured but unselected; no Bybit adapter or credentials
were added. This comparison opens neither the authenticated read-only gate nor
the paper lifecycle gate.

The complete checkpoint matrix is maintained in
[`gate-matrix.md`](gate-matrix.md). It preserves the distinction between
`TESTED`, `LOCALLY MEASURED`, `EXTERNALLY MEASURED`, `QUALIFIED`,
`QUARANTINED`, `PENDING_STABILITY`, and `PENDING_OPERATOR_ACTION`.

## Phase 3 real source evidence

The bounded read-only runner is
[`scripts/qualify_phase3_sources.py`](../../scripts/qualify_phase3_sources.py).
It uses only reviewed public HTTPS endpoints, persists raw response bytes before
parsing, replays successful records, rejects duplicate raw appends, and records
quality findings without persisting response bodies in the summary report. It
does not load credentials, call a production Coinbase host, substitute another
venue, or open any trading authority.

The latest machine-generated evidence is at
`artifacts/phase3/source-qualification/20260810T044558.818461Z/phase3-v3-core-source-qualification.json`
with evidence SHA-256
`d435e99b59d815700ccfc5d75e309632ecc91fa1aea3cd3b6c7157a02df272bf`.
Seven bounded public calls were made. The native BTC-USD ticker, Deribit BTC
index, and SEC official RSS operations passed raw-spool replay and quality
checks. The native ETH-USD operation failed with HTTP 404 because the current
Coinbase Sandbox product set has no ETH-USD market; GDELT failed with HTTP 429.
The report records those failures and remains
`EXTERNALLY MEASURED / PENDING_EXTERNAL_EVIDENCE`. Earlier runner defects are
preserved as quarantined incidents under the preceding Phase-3 evidence roots;
they are not used as gate evidence.

A fresh bounded retry on 2026-08-10 made seven public calls and independently
recorded the same safe outcomes at
`artifacts/phase3/source-qualification/20260810T201653.611706Z/phase3-v3-core-source-qualification.json`
with SHA-256
`60cac1ba77fa31735c87b02e29125985e9d4e69b2e592886e317b0ed61ecca01`:
Coinbase BTC-USD ticker, Deribit BTC index, and SEC RSS raw-spool replay
passed; Coinbase ETH-USD returned sanitized HTTP 404 and GDELT returned
sanitized HTTP 429. The root remains `EXTERNALLY MEASURED /
PENDING_EXTERNAL_EVIDENCE`; no source substitution or trading write occurred.

The separate Coinbase Sandbox WSS evidence is at
`artifacts/phase3/coinbase-wss-qualification/20260810T044142.351959Z/phase3-coinbase-wss-qualification.json`
with SHA-256
`a41fa2367a7f940e8197d5f8e0188765f9c522086091f93df988e0b2abbde702`. Both
12-second public connections received subscription acknowledgements and
replayed their ticker events from raw bytes. Freshness passed on both
connections, with maximum provider-event age 2.078 seconds and maximum
heartbeat interval 1.015 seconds. Provider sequence gaps were observed on both
connections, so this is real partial measurement, not WSS qualification or
Phase-3 admission. The WSS runner does not load credentials or create
execution authority.

The delivery-guaranteeing level-2 qualification is implemented in
[`scripts/qualify_phase3_coinbase_level2.py`](../../scripts/qualify_phase3_coinbase_level2.py)
with focused coverage in
[`tests/phase3/test_coinbase_level2_qualification.py`](../../tests/phase3/test_coinbase_level2_qualification.py).
The direct `level2` channel delivered heartbeats but no snapshot during its
bounded run and remains incomplete. The public `level2_batch` channel produced
the measured evidence at
`artifacts/phase3/coinbase-level2-qualification/20260810T052805.696329Z/phase3-coinbase-level2-qualification.json`
with SHA-256
`dc620a8fa41458fa4f89396e33687b13750461a3cd643be1b18d0588092e23de`.
It recorded one snapshot, 79 updates, 12 heartbeats, zero validation failures,
matching live/replay book-state SHA-256
`170a4fb548279355bb307404013cb10cc8e421d465b59a552dc65b5a8c1231b9`, maximum
event age 0.576 seconds, and maximum heartbeat interval 1.081 seconds. This is
bounded external source evidence only; continuous recovery, source
disagreement, and Phase-3 admission remain pending.

Latest local verification (2026-08-11 UTC, after the Phase-3 qualification-validator changes) used an isolated locked environment
created with the repository's declared optional extras:
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 <verify-env>/bin/python scripts/verify_acceptance.py`
passed all eleven phase suites, with suite results of
Phase 0/1/2/3/4/5/6/7/8/9/10 = 128/152/126/66/19/34/10/7/27/18/5. Suite totals
overlap a few shared contract tests. A single-process
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 <verify-env>/bin/python -m pytest -q`
passes all 607 tests with every declared optional extra active in the isolated
locked verification environment. The acceptance runner stops at the first failed
phase, so later suites are never counted as evidence after an earlier gate
failure. The Phase 0 inventory was regenerated at
`artifacts/phase0/availability.json` (ignored runtime output), and remains an
availability record rather than an admission decision. The local static and
reproducibility checks pass for Ruff lint, dependency locking, bytecode compilation,
diff hygiene, tracked secret/model-weight checks, and the dashboard TypeScript/Vite
build. The recent scoped code changes are formatted. A repository-wide Ruff
format check passes with all 281 Python files formatted.
The dashboard build passes with `npm run build` from `dashboard/`. The complete
verification environment was isolated under `/tmp` so the active selected-model
stability worker continued using its original environment unchanged; no remote
route retry was started.

Model stability evidence is still external and pending. On 2026-08-08, a
pre-format 24-hour attempt was interrupted after the pinned worker hashes
failed closed against the finalized source; its failed/quarantined cycles are
preserved in the ignored stability evidence directory. A fresh admission root,
`artifacts/phase0/model-runtime-qualification/runtime-admission-post-format-20260808`,
was attested against the formatted worker and passed a one-cycle smoke for all
three pending role candidates. The supervised replacement run at
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-post-format-final-20260809`
completed with 273 passing cycles but only `23.968570833055555` elapsed hours;
its summary status is `short_smoke_complete`, not a 24-hour pass. Its summary
SHA-256 is `ec8208a4419aef1f1a85dc0d43e984feb6bb6f45b92a65fd67b1be956bad1661`.
The terminal-sample runner now resolves all startup inputs to absolute paths
and accepts an explicit `--repository-root` so a transient WSL working-directory
loss cannot terminate a long run. The first fresh root
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-terminal-sample-20260810`
recorded seven passing cycles but exited at cycle execution with a sanitized
`FileNotFoundError`. The r2 root recorded eight passing cycles before the same
failure; its immutable interruption record SHA-256 is
`4b1c33ba1762fcbad67ce6b9a54ed82ba7531bb6d93a2d1585c35fd20e29c5ac`. Neither
root is resumed or concatenated. A fresh immutable runtime-admission root was
attested, the one-cycle cwd-fix smoke passed with all candidates and status
`short_smoke_complete`, and replacement r3 is active under PID `70598` from
`2026-08-10T18:07:25.593600Z`; 79 cycles had passed at
`2026-08-11T01:15:16.975316Z`, the latest record hash was
`1130100d0cff6fd829d7546d147d1b7220f4d4a0e70c56672443e5c5e355c7d2`, and no
24-hour result exists yet.

The Phase-1 local operational report has SHA-256
`6e8cd86017dacea7b4a0fff8e9ea41901ec4bb7ee02961f5811dcbb7266342b2` and
records zero network calls, three auditable configuration activations with
restart-persistent rollback, and byte/row-identical Bronze rebuild output. It
does not satisfy the real venue, Phase-7, or Phase-10 gates.

The latest Phase-0 component evidence report has SHA-256
`6914b9e1ba508777a3c3edd47433c5a340be06f73857ae600b84c68510fdf4b7` and
records passing local probes for the guarded Nautilus replay seam, installed
PydanticAI/Prefect/Hamilton runtime seams, deterministic Parquet manifest plus
DuckDB reads, the repository Hermes isolation boundary, and two in-memory
rclone adapter restores. It records zero network calls, credentials, or paper
orders. Real rclone/provider restore remains quarantined; the report does not
record or imply a Phase-0 pass.

## Storage lifecycle capability — S0–S14 (2026-12-29..2026-12-31)

The tiered storage lifecycle is implemented as local/tested infrastructure;
no real archival, retrieval, or retention execution is claimed. Design basis:
[storage lifecycle inventory](../evidence/storage-lifecycle-inventory-2026-12-29.md)
(#430) and [backend evaluation](../evidence/storage-backend-eval-2026-12-29.md)
(#431, rclone crypt retained as the only cold path). Slices: S0/S1 #433, S5
#434, S6 #435, S3 #436, S7 #437, S8 #438, S9 #439, S10 #440, S2 #441, S4 #442,
S11 #443, S12 #444, S14 #445, S13 offline shallow-listing fallback #452.
Per-slice evidence: `docs/evidence/storage-s01-…md` through
`storage-s14-…md` and `storage-s13-shallow-listing-2026-12-31.md`. COLD archive
remains `EXTERNALLY MEASURED / PARTIAL / NOT QUALIFIED` (Provider B raw-layer
recursive listing); S13's shallow fallback is offline-only and needs a fresh
explicit `--real` qualification root from the owner. Budget/pressure
enforcement ships warn-only (`configs/storage.yaml`, 100 GiB default, 10 GiB
reserve); the retention planner is dry-run only (no executor). `C:` had ~14 GiB
free at the 2026-12-29 measurements (S0 ~16 GiB), so 100 GiB HOT/WARM placement
is an owner decision. Owner actions:
[owner decision packet](../runbooks/owner-decision-packet-2026-12-31.md).

## Two-provider rclone-crypt evidence

The typed archive boundary now supports independent provider A/B raw and crypt
aliases while preserving the historical singular adapter contract. The runner
[`scripts/qualify_rclone_archive.py`](../../scripts/qualify_rclone_archive.py)
uses only the `ARCHIVE_RCLONE` scope and passes a minimal process environment to
`rclone`; it never sources `secrets.env` or persists command output.

The first controlled real opt-in attempt was recorded at
`artifacts/phase0/rclone-crypt-qualification/20260810T003430.872217Z/rclone-crypt-qualification.json`.
It generated a fresh harmless source artifact, found no populated scoped
archive values, and made zero network calls. After the operator populated the
same repo-local ignored file, the fresh root
`artifacts/phase0/rclone-crypt-qualification/20260810T152950.120379Z/`
measured independent Provider A/B crypt uploads/restores and three-way SHA-256
equality. All recovery drills passed. Provider A raw-layer enumeration passed,
but Provider B raw-layer recursive enumeration returned a sanitized provider
command failure, so this is real partial evidence rather than archive
qualification. The report SHA-256 is
`be61fd185821d2ee4b7f38c92694828f63d0b92e7e7667414e8807b1c9b0f7bf`; the
manifest SHA-256 is
`202e1564c1b56fcde7a50e2a0307cbd36a2e05771e6f308c1de51584d3ed9093`.
The runner fix applying the bounded timeout to raw listings is covered by
`tests/phase0/test_rclone_qualification.py`. The manual copy/restore statement
is still not promoted into repository admission evidence.

| Archive evidence class | Current state | Evidence truth |
|---|---|---|
| Adapter fixture-tested | `IMPLEMENTED / TESTED` | In-memory adapter and two-provider automation tests pass; no external claim |
| Real Provider A upload/restore | `EXTERNALLY MEASURED / PARTIAL` | Upload, crypt restore, three-way hash participation, and raw-layer opaque-object check passed in the latest root |
| Real Provider B upload/restore | `EXTERNALLY MEASURED / PARTIAL` | Upload, crypt restore, and three-way hash participation passed; raw-layer recursive enumeration returned a provider command failure |
| Independent two-provider restore | `EXTERNALLY MEASURED / NOT QUALIFIED` | Source SHA equaled both restored SHA values, but the required Provider B raw-layer backing check is incomplete |
| Failure/recovery qualification | `EXTERNALLY MEASURED / PARTIAL` | All listed injected and real survivor drills passed in the latest root; overall gate remains closed by Provider B raw enumeration |

The isolated DuckLake comparison is recorded at
`artifacts/phase0/ducklake-comparison/20260809T162300Z/ducklake-comparison.json`
with SHA-256
`77b88992a8dfd64d47ad4da0ee73d197644bb8a21a54d3199b254f4742026154`. It
validated snapshot/time-travel, reopen, and portable-copy recovery, then
rejected DuckLake because its catalog/extension/resource footprint and explicit
relocation override did not justify a second catalog for this laptop baseline.

The pinned upstream Hermes runtime review is recorded at
`artifacts/phase0/external-hermes-review/20260809T162031Z/external-hermes-review.json`
with SHA-256
`2fcfe86c151bffe2f4c59af0f7e0e029005a4ad94675c47fc3c18348a151b51c`. It
completed one synthetic loopback coordinator/subagent task inside WSL2 user,
mount, network, and PID namespaces, measured 126,508 KiB peak RSS, and denied
non-loopback networking. It explicitly does not attest filesystem restriction,
seccomp, direct native syscalls, C-extension escapes, or a real provider route;
formal Phase 8 remains closed.

The exact-route stability runner is implemented in
`scripts/run_remote_route_stability.py` with append-only contracts in
`src/advisorai/phase0/remote_stability.py` and tests in
`tests/phase0/test_remote_stability.py`. The Novita run at
`artifacts/phase0/remote-route-stability/20260809T162800Z` is failed/quarantined
after an upstream shared-pool HTTP 429; its incident report SHA-256 is
`825e78c3cf416df52ddd1e7b51b4df7801c6bde3adee08149158602ff183a9d6`. The
DigitalOcean root
`artifacts/phase0/remote-route-stability/20260809T173237.710604Z` recorded 62
cycles, including three immutable upstream shared-pool HTTP 429 gateway
abstentions, and was stopped and quarantined. Its incident report SHA-256 is
`f58eee4632a644655d6f9edd563091740799beec40d3f1048394d6d5541410ea`.
The replacement root
`artifacts/phase0/remote-route-stability/20260810T034500Z` was active under PID
`13831`, recorded 11 passing cycles and then an immutable HTTP 429 gateway
abstention, and is quarantined with incident SHA-256
`805d763d69841515f7beb676ec2a0dea2e2043106dbb4dbc43b292bff4350e9f`. The
corrected runner was then started under user systemd at
`artifacts/phase0/remote-route-stability/20260810T053600Z`; its first bounded
probe ended in a sanitized `deadline_exhausted` gateway abstention, and the
root is quarantined with incident SHA-256
`5b6d5ffe9133811a664f24151b95fcd850f130cff718bc6ed1eae9289178cff1`. No
DigitalOcean route window is currently active; failed samples are not
concatenated. A future retry remains provider-availability/time-dependent.
The superseded pre-attestation roots remain preserved: the 20260809T171000Z
root is quarantined by incident SHA-256
`302220c0b2be692de953848d7cf2b8058baceb271581a776f52f82c3d13f8677`, and the
20260809T173059.039176Z schema-label smoke is quarantined by incident SHA-256
`a3f8a51aeb5a437b1dd5c570cf86ce2cc4eb47b86e108055fcbf0b0ae34a9f8e`.

The Phase-8 capability evidence report has SHA-256
`d6e44c90574c5209bd658319637605a00269fe49fe9cad7120766ecdc2cd79e5` and
records two identical Hermes child-process outputs, enforced child socket/DNS,
read-only filesystem, conventional sensitive-path and process-environment
metadata policies, secret scrubbing, untrusted RSS content preservation, an
11-event ledger lifecycle through `active_read`, restart hydration, read-only
broker execution, and rejection of forbidden/write authority. It records zero
network calls, credentials, and paper orders. The formal Phase-8 gate remains
pending and no capability is globally admitted.
The local process policy does not attest direct native syscalls or C-extension
escapes; OS-level sandbox evidence remains an external requirement.

The real local OS-boundary probe is recorded at
`artifacts/phase8/os-sandbox-probe/20260810T050947.907604Z/phase8-os-sandbox-probe.json`
with SHA-256
`1671cd03a821a5751ff046d3732c009cb5a727b6b59d8e1bc89dc829196a7b1a`. The
probe used a pre-existing pinned local image with the explicit local Docker
socket, network disabled, a root-identity read-only-root check, a constrained
writable tmpfs, dropped capabilities, no-new-privileges, CPU/memory/PID
ceilings, and no repository or credential mounts. The report's formal-admission
flag is false: the bounded unshare/mount probes were denied, but universal
native syscall and C-extension containment, production-tree isolation,
credential isolation, and a real Hermes capability task are still not attested.
