# Phase 0 local model-runtime qualification

> **Current planning interpretation (2026-09-30):** this runbook and its
> candidate tables describe historical qualification work. The active
> integration baseline is defined in the [architecture](../../advisorai-federated-multi-agent-quant-architecture-v3.md)
> and [Phase 4 plan](../plans/phase-04-quant-baselines.md). Do not acquire
> weights or launch a bake-off as part of this documentation change. A bounded
> Level A adapter check is the integration requirement; the historical
> 24-hour stability procedure is optional diagnostic/server-profile work,
> not a workstation prerequisite. Existing reports and run roots are
> unchanged.

This workstream qualifies local model runtimes after the reviewed
`transformers==5.5.4` / `huggingface-hub==1.26.1` migration. It is isolated
from `PolicyGateway`, secrets, broker/execution, `RiskKernel`, and OMS code.
No model weights are stored in the repository.

## Run a short smoke qualification

From the repository root:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python \
  scripts/qualify_model_runtimes.py \
  --output artifacts/phase0/model-runtime-qualification
```

The command runs the five mandatory baselines, writes one sanitized manifest
per candidate, writes a forecast-baseline comparison, and projects the results
into the existing pending `BakeoffGate`. It never downloads a checkpoint. A
missing runner, missing cache, missing artifact hash, prohibited/gated terms or
runtime, incompatible dependency, or invalid output is recorded as
`quarantined`/`failed`; it is never replaced by another model family.

Evidence is ignored local evidence under:

```text
artifacts/phase0/model-runtime-qualification/<run-id>/
```

Each run directory includes `index.json`, candidate manifests,
`bakeoff-gate.json`, and `forecast-baseline-benchmark.json`. The parent
directory contains only mutable `latest.json`/`index.json` pointers; prior run
directories are never overwritten. The run index explicitly records that a
24-hour stability run has not been performed. Treat run files as immutable:
the writer refuses to overwrite changed evidence.

## Initial pinned roster

The registry in `advisorai.phase0.runtime_qualification` records the Hub/Git
repository ID, immutable revision, complete repository file list, license,
external cache path, and explicit task role:

| Candidate | Repository | Revision | Role |
| --- | --- | --- | --- |
| ModernFinBERT | `tabularisai/ModernFinBERT` | `6c6de8332ea7f6824c0f8917358dce1e669c1710` | primary general finance sentiment candidate |
| FinBERT-MiniLM | `9mark9/finbert-minilm-sentiment` | `fdbfec0cd09610bd5af26da8998507fe7838e838` | fast CPU sentiment candidate |
| Finance DeBERTa-v3 | `anabdd/finsentiment-deberta-v3-base` | `f2312de96d6cfe6251da37afb0e99b8e29885bdd` | higher-capacity sentiment challenger |
| IBM TTM-R3 | `ibm-granite/granite-timeseries-ttm-r3` | `ea17cfd2e3edcaea21eb8dcecd18bf88971482fa` | primary lightweight forecast candidate |
| IBM TTM-R2 | `ibm-granite/granite-timeseries-ttm-r2` | `d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f` | previous-generation forecast control |
| TSPulse | `ibm-granite/granite-timeseries-tspulse-r1` | `2e64fcdc2a06d3565dfadaf0065c0ab5055f80f2` | anomaly/integrity/regime features only |
| Chronos-2-small | `autogluon/chronos-2-small` | `ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a` | GPU forecast challenger |
| Kronos-mini | `NeoQuasar/Kronos-mini` | `f4e68697d9d5aed55cef5c96aabc3376bcad9f81` | GPU forecast challenger |
| Kronos-small | `NeoQuasar/Kronos-small` | `901c26c1332695a2a8f243eb2f37243a37bea320` | GPU forecast challenger |
| Kronos tokenizers | `NeoQuasar/Kronos-Tokenizer-2k` / `-base` | pinned separately in registry | tokenizer pins |
| TabPFN-TS (later) | `PriorLabs/tabpfn-time-series` | `a756ae3fb3af82c903c39e1cd71864ff5252bc4d` | later GPU challenger |

External caches default to `~/.cache/advisorai-v3/models/<candidate>` and must
remain outside the repository. Before a model can be measured, any known
private-use terms must be non-blocking, and its isolated execution `RuntimePin`,
immutable lock-artifact SHA-256,
exact worker interpreter/executable hash, worker hash, and every declared
artifact SHA-256 must pass. External candidates are never imported into the
AdvisorAI core interpreter: the parent sends a sanitized JSON request to the
exact `RuntimePin` Python executable and validates the worker's reported
`sys.executable`, package versions, lock identity, environment fingerprint,
and runner identity. Worker processes set `HF_HUB_OFFLINE=1` and
`TRANSFORMERS_OFFLINE=1` and install a socket guard; any network attempt is a
failed privacy result. Runtime artifacts and provenance artifacts are
separate; unexpected loadable files (including `.py`, `.so`, `.dll`, `.sh`,
and unreviewed Pickle-style model files) are rejected. `cached_artifact_inventory()`
hashes every regular cached file for the sanitized manifest.

## Exact-revision acquisition

Acquire one active candidate at a time. The acquisition process reads only the
`MODEL_REGISTRY` credential scope, uses anonymous access when possible, and
never passes a Hub token to the offline runtime worker:

```bash
uv run python scripts/acquire_model_artifacts.py ttm-r3
```

The command downloads the reviewed file list at the frozen 40-character
revision into a temporary directory under
`~/.cache/advisorai-v3/staging/`, hashes every file, and atomically promotes an
exact clean closure to
`~/.cache/advisorai-v3/models/<candidate>/<revision>/`. It does not qualify
from a raw Hugging Face cache. Existing immutable cache content is reused only
when every file hash is identical; conflicting content is never overwritten.
Cross-host redirects do not receive the registry authorization header.

Sanitized acquisition and checkpoint-pin evidence is written beneath a new
run directory under `artifacts/phase0/model-runtime-qualification/`. Model
weights and machine caches remain outside Git and outside the repository.

AdvisorAI is currently a private, personal installation. License declarations
are retained as provenance and do not affect technical scores or selection.
Only authoritative terms that explicitly prohibit this private use, or gated
terms that require the user to accept them, block a candidate. Missing or
ambiguous metadata is recorded as `unknown` and qualification continues.
ProsusAI/finbert is no longer an active runtime candidate; ModernFinBERT
replaces it. Existing compatibility identifiers may remain for historical
evidence, but smoke and acquisition workflows do not schedule its weights.

Granite TTM-R3 Lite is described upstream as a variant within the single R3
family artifact. The current repository exposes one config/weight closure and
no separately immutable Lite checkpoint or configuration identity, so
AdvisorAI does not fabricate a separate `TTM-R3 Lite` candidate. It will be
added only if an independently reproducible upstream identity becomes
available.

## Qualification boundary

`run_runtime_qualification()` measures clean load, one inference, repeated
inference, task-typed small-batch inference, cold/warm latency, background RSS,
optional CUDA VRAM, output schema, NaN/Inf rejection, repeatability policy,
unload and post-unload recovery, offline-only execution, and resource ceilings.
GPU candidates use the existing `GpuModelLease`, so at most one GPU family is
resident at once.

`run_finbert_qualification()` uses a fixed public finance-text fixture and
requires labels from `{positive, negative, neutral}` plus normalized
`confidence`/Hugging Face `score` in `[0, 1]`. `run_tspulse_qualification()` uses the feature dataset and cannot
construct a price-forecast task. Forecast records compare naive, drift,
seasonal, linear, and LightGBM through the existing `ForecastEvaluation`
contract. One synthetic series is explicitly insufficient for superiority or
promotion claims; point-in-time AdvisorAI datasets can implement the same
versioned `BenchmarkDataset` interface later.

The short run is integration evidence, not comparative model admission. Under
the current workstation plan, repeated model load/inference/unload and bounded
resource behavior are evaluated in full-system session validation; a
24-hour-only threshold is no longer mandatory. A single synthetic forecast
series cannot establish superiority. Stochastic forecast candidates are
characterized under their declared repeatability policy rather than being
incorrectly required to produce byte-identical paths.

## Real public-data bake-off (2026-08-07)

The current machine-readable result is
`configs/models/phase0_local_roster.json`. It binds the immutable report at
`artifacts/phase0/model-runtime-qualification/local-bakeoff/20260807T223542.052232Z/local-model-bakeoff.json`
with report hash
`73c8e69e8a6993c11bff64387e55ad20220be67eae007bd6f31957186a253f84`.
The forecast snapshot contains 2022–2025 daily AAPL, MSFT, NVDA, BTCUSDT,
ETHUSDT, and SOLUSDT observations. Evaluation uses 24 chronological
walk-forward cases, 512 observations of context, a 30-observation horizon, and
no future-fitted preprocessing. The sentiment snapshot is the exact
`gtfintechlab/financial_phrasebank_sentences_allagree` revision
`e0ecd7f315af02460bbb107d7588c5a6fa5df573`; the fixed evaluation subset is
balanced across 180 public phrases.

The measured role decisions are evidence-led rather than name-led:

| Role | Current candidate | Evidence state | Key result |
| --- | --- | --- | --- |
| forecast primary/fast | TTM-R2 | pending 24h stability | MASE 5.7045; lowest measured MASE |
| lightweight challenger | TTM-R3 | qualified | MASE 6.1802 |
| probabilistic forecast | Chronos-2-small | qualified | MASE 6.2321; 10–90% coverage 0.7764 |
| forecast challengers | Kronos-mini / Kronos-small | qualified | MASE 10.7781 / 17.0319 |
| feature/regime | TSPulse | qualified | six finite features over 24 cases; no price forecast |
| financial sentiment primary | finance DeBERTa-v3 | pending 24h stability | macro-F1 0.9889 |
| financial sentiment fast | FinBERT-MiniLM | pending 24h stability | macro-F1 0.9722; 120.15 items/s |
| financial sentiment challenger | ModernFinBERT | qualified | macro-F1 0.7645 |
| later forecast challenger | TabPFN-TS | waiting for user acceptance | gated upstream acquisition returned 401 |

The seasonal-7 baseline achieved MASE 5.8996, so TTM-R2 is the only external
candidate that beat the best mandatory baseline on the primary scale-normalized
metric in this snapshot. This is a model-role decision, not a profitability or
live-capital claim. ModernFinBERT remains the active ModernBERT-family
challenger, but measured AdvisorAI evidence selected DeBERTa for quality and
MiniLM for the CPU fast path. ProsusAI/finbert is inactive and was not
downloaded.

Reproduce a full short bake-off from already-acquired caches and admissions:

```bash
uv run python scripts/run_local_model_bakeoff.py \
  --forecast-snapshot ~/.cache/advisorai-v3/benchmark-data/public-daily-0f84a34fb0537ecb/forecast-snapshot.json \
  --sentiment-snapshot ~/.cache/advisorai-v3/benchmark-data/phrasebank-4a48c245f5260c96/sentiment-snapshot.json \
  --admission-root artifacts/phase0/model-runtime-qualification/runtime-admission-final-20260808T020000Z
```

## Historical stability runner and optional diagnostics

`scripts/run_model_stability.py` was used to repeatedly qualify the pending role
candidates through their pinned isolated interpreters. It stores an fsync'd,
hash-chained JSONL log, verifies the immutable benchmark hashes, supports a
fixed run directory for safe restart, and uses the existing `StabilityWindow`
contract. The historical 24-hour requirement is superseded for the workstation;
the procedure remains available only for optional diagnostics or a separately
admitted server profile. Do not run it solely to unblock current infrastructure.

Admission manifests also pin the worker source hash. Any source or formatting
change after a manifest is frozen must fail closed: stop the old supervisor,
preserve its append-only cycles and interrupted status, attest a new admission
root with `scripts/freeze_model_runtime.py`, run a one-cycle smoke, and start a
new run directory. Never edit an old admission manifest or append new samples
to a run whose source hash no longer matches.

```bash
setsid nohup bash -c 'cd /mnt/c/projects/advisorai-v3 || exit 1; exec /mnt/c/projects/advisorai-v3/.venv/bin/python /mnt/c/projects/advisorai-v3/scripts/run_model_stability.py \
  --forecast-snapshot /home/maaro/.cache/advisorai-v3/benchmark-data/public-daily-0f84a34fb0537ecb/forecast-snapshot.json \
  --sentiment-snapshot /home/maaro/.cache/advisorai-v3/benchmark-data/phrasebank-4a48c245f5260c96/sentiment-snapshot.json \
  --report /mnt/c/projects/advisorai-v3/artifacts/phase0/model-runtime-qualification/local-bakeoff/20260807T223542.052232Z/local-model-bakeoff.json \
  --admission-root /mnt/c/projects/advisorai-v3/artifacts/phase0/model-runtime-qualification/runtime-admission-post-cwd-fix-20260810 \
  --run-directory /mnt/c/projects/advisorai-v3/artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-terminal-sample-20260810-r3 \
  --repository-root /mnt/c/projects/advisorai-v3' \
  > /mnt/c/projects/advisorai-v3/artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-terminal-sample-20260810-r3.nohup.log 2>&1 < /dev/null &
```

The first fresh root
`phase0-selected-24h-terminal-sample-20260810` recorded seven passing cycles
but exited at cycle execution with a sanitized `FileNotFoundError` because its
worker cwd was unavailable. The r2 root
`phase0-selected-24h-terminal-sample-20260810-r2` recorded eight passing
cycles before the same cwd failure; its interruption record SHA-256 is
`4b1c33ba1762fcbad67ce6b9a54ed82ba7531bb6d93a2d1585c35fd20e29c5ac`. Both
roots are preserved and must not be resumed, repaired, or concatenated. The
runner now resolves all startup inputs to absolute paths and accepts an
explicit `--repository-root`; the one-cycle cwd-fix smoke passed in
`phase0-selected-24h-cwd-fix-smoke-20260810` with all candidates measured and
status `short_smoke_complete`. The fresh real-duration replacement is active
under PID `70598` at
`phase0-selected-24h-terminal-sample-20260810-r3` using the new immutable
runtime-admission root.

At the latest documented read-only inspection, r3 had completed 107 passing
cycles. Its last record at `2026-08-11T03:47:10.345140Z` has SHA-256
`c3e9e65afe59a78c80687ca19243e28cbf70f227131e4f207c1a05c8bd34b02f`.
The 24-hour result does not yet exist; preserve the process and do not
concatenate predecessor roots.

The 24-hour result was an admission condition under the historical roster
policy. That condition is superseded for the workstation. Do not edit old
roster manifests or report the old thresholds as passed/rejected differently;
the current reference fabric and its per-scope admission decisions are
documented in the architecture and phase plans. This historical result did
not approve paper execution or live capital.

On 2026-08-08, the pre-format run was interrupted after the finalized
repository formatting made its old worker hashes invalid. Its failed cycles
remain at
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h`.
The fresh post-format admission root passed a one-cycle smoke for TTM-R2,
Finance DeBERTa-v3, and FinBERT-MiniLM. The supervised 24-hour replacement was
run at
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-post-format-final-20260809`;
all 273 cycles passed, but its terminal summary ended at
`23.968570833055555` hours because the runner did not sample at/after the
duration boundary. Its summary SHA-256 is
`ec8208a4419aef1f1a85dc0d43e984feb6bb6f45b92a65fd67b1be956bad1661`.
The runner now requires a real terminal sample at/after the target. The
interrupted r1 and r2 roots and their failed-process logs remain separate from
the active fresh root
`artifacts/phase0/model-runtime-qualification/stability/phase0-selected-24h-terminal-sample-20260810-r3`
under PID `70598`. The prior 20260808 root and all predecessor 20260810 roots
must not be concatenated.

The pre-merge two-cycle smoke completed with all three candidates passing. Its
append-only log is
`artifacts/phase0/model-runtime-qualification/stability/20260807T225158.694501Z/cycles.jsonl`
(SHA-256 `30a387c9ee2a824c45babe9047691fc23126aef67fa39fd84227bffe9f61cf23`).
Its status is correctly `short_smoke_complete`, never a 24-hour pass.

## Roster reconciliation (2026-12-11, dated addendum)

This addendum supersedes the role assignments in the historical tables
above where they conflict; those tables and their evidence are preserved
unchanged. Labels: **active** = current frozen fabric / default route;
**challenger** = measured candidate, not promoted; **dropped/rejected**
= measured against; **qualified** = bounded benchmark only. Sources:
merged free-model qualification matrix (#291) and the GPU-first benchmark
(#308, **draft** — single synthetic SPY window, cutoff 2847, 512-bar
context, naive MAE 107.83 bps; no promotion claims).

### Local fabric (I4 frozen reference roster)

| Model | Reconciled role | Basis |
|---|---|---|
| Chronos-2-small | **Active — probabilistic forecast.** Keep CPU-resident: GPU ≈ CPU latency at batch-1 (#308: 107.43 bps both devices, 117 MiB VRAM on CUDA). | I4 evidence on main (2026-12-10); #308 draft corroborates |
| TTM-R2 | **Active — independent temporal control**, CPU fp32 only. CUDA fp16 produced non-finite outputs (#308) — dtype guard required before any GPU fp16 use. | I4 evidence on main; #308 draft guard note |
| Kronos-small | **Active — OHLCV forecast.** CUDA fp32 inference 0.20 s vs 2.0 s CPU (#308); cross-device MAE delta is sampling noise. | I4 evidence on main; #308 draft |
| Kronos-base | **Challenger only — must NOT replace small.** Fits easily (450 MiB VRAM fp32) but MAE 737.59/700.17 bps vs small 178.65 on this window, 1.6-2.7x slower inference (#308). | #308 draft, single window |
| Chronos-2 (full) | **Challenger only.** 110.08 bps / 466 MiB VRAM vs small 107.43 / 117 MiB (#308); no measured gain justifying replacement. | #308 draft, single window |
| TTM-R3 | **Rejected as measured** (supersedes the historical "lightweight challenger/qualified" rows above for this pinned granite-tsfm 0.3.12 path): non-finite in 2 of 4 runs, 1111.65-1195.77 bps when finite (#308). Re-admit only via a new preregistered multi-window trial. | #308 draft, single window |
| LightGBM | **Active — structured baseline** (unchanged). | I4 evidence on main |
| finbert-minilm | **Active — fast sentiment primary** (unchanged; see I4 size-blocked note in roadmap: ModernFinBERT challenger-only/not qualified, finsentiment-deberta-v3 dropped from active roster). | Roadmap I4 evidence on main |
| BGE-small (embeddings) | **Active — local embeddings** via the fail-closed Embedder port (#286, merged). CUDA route is a measured win when GPU-resident (0.051-0.101 s vs 0.418 s per 100 texts, batch-32; cosine >= 0.999999 vs CPU, #308 draft); CPU default remains fine. | #286 merged; #308 draft |
| TSPulse, TabPFN-TS, Kronos-mini | **Unchanged** from tables above (feature/regime-only; gated/waiting; challenger resp.). No new evidence in #308/#291. | Historical tables above |

### Remote free chain (gateway-routed, $0-verified at preflight)

| Model / alias | Reconciled role | Basis |
|---|---|---|
| `meta/muse-ember-1.1:free` (primary/base route; TierLevel L2) | **Active default** for council/smoke/research. Qual matrix (#291, merged): T1/T3 PASS, T2 unproven (`blank_content`, no quality sample — retest at >=180 s spacing before relying on it for reasoning-formatted roles). Dated-snapshot resolution verified (#290). | #291 merged, bounded n=1-3 cells |
| `nvidia/nemotron-3.5-super-vl:free` | **Proven first fallback** — only candidate passing all three qual tasks (#291). | #291 merged, bounded |
| `openrouter/free` / pinned `nvidia/nemotron-3-ultra-550b-a55b:free` | **Third fallback** — T1-proven (#291); router identity rotates to dated snapshots, recorded per call. | #291 merged, bounded |
| `liquid/lfm-3-1.7b:free` | **Inconclusive** — both attempts fast-429'd, no quality sample; do not list ahead of proven candidates. | #291 merged |
| `nvidia/nemotron-3.5-lightning:free` | **Preflight-clean, untested** (no calls; call budget exhausted). Candidate for next bounded pass. | #291 merged |
| Gemini/Gemma direct route | **Not active — keys verified absent** in the only carrying scope (`LITELLM`); no live catalogue/completion/quota verified. Owner-reported allowances remain unverified claims; any future free route is `CONTRIBUTOR_PUBLIC`/`PUBLIC`-only. | #305 merged (`gemini-gemma-verification-2026-12-11.md`) |

No roster promotion follows from #308 (draft, one synthetic window) or
from #291's small-n cells. I4 remains IN PROGRESS; the machine-readable
roster JSON is unchanged by this addendum.

## Model roster inventory (2026-12-11, dated addendum)

Canonical inventory consolidating the historical tables, the 2026-12-11
roster reconciliation above, and merged evidence through #313. Where this
addendum conflicts with earlier placement/role notes, this addendum governs;
the earlier text and evidence are preserved unchanged. No status below is
flipped beyond its cited evidence. Machine-readable sources on `origin/main`:
`configs/models/phase0_local_roster.json` (roster `2026-08-07.1`),
`configs/models/phase0_model_roster.json`, and per-candidate pins under
`model_runtimes/<candidate>/requirements.in`. (There is no
`configs/model_runtimes.yaml` on main.)

Status vocabulary: **active-qualified** = in the current frozen fabric with
measured inference; **reference** = retained comparator/backend, not a
promoted primary; **challenger** = measured, not promoted;
**rejected-as-measured** = measured against on the pinned path named;
**deferred** = not (yet) evaluated, not acquired, or pending a fit/license
measurement — deferral is not a quality verdict; **placeholder** = name
only, no implementation.

### Local fabric

| Model | Status | Placement | Evidence pointer | Marginal-value verdict |
|---|---|---|---|---|
| Chronos-2-small (`autogluon/chronos-2-small@ddec0131`) | active-qualified | CUDA fp32 | Phase-0 bake-off MASE 6.2321, 10–90% coverage 0.7764 (`configs/models/phase0_local_roster.json`); I4 real inference (roadmap, 2026-12-10); #308 (merged): 107.43 bps, 117 MiB VRAM, GPU≈CPU latency at batch 1, fp32 exact across devices | Keep — sole probabilistic-forecast role. Placement decision: CUDA fp32 when the GPU lease is held (fp32 is the exact-parity dtype); this supersedes the earlier CPU-resident placement note only |
| TTM-R2 (`ibm-granite/granite-timeseries-ttm-r2@d6a79570`) | active-qualified | CPU fp32 (CUDA fp32 exact, no gain; fp16 prohibited) | Phase-0 MASE 5.7045, lowest measured, only candidate beating seasonal-7 (5.8996); I4 forward pass 153.16 bps vs naive 107.83 (roadmap); #308: CUDA fp16 non-finite, fp32 exact | Keep — independent temporal control; value is family diversity, not single-window alpha. fp16 guard required before any GPU fp16 use |
| Kronos-small (`NeoQuasar/Kronos-small@901c26c1`) | active-qualified | CUDA fp32 | Phase-0 qualified (MASE 17.0319, CUDA); I4 OHLCV pass (roadmap); #308: CUDA fp32 178.65 bps, 0.20 s vs 2.0 s CPU inference, 138 MiB VRAM | Keep — sole OHLCV/K-line family. Cross-device MAE delta is sampling noise (#308 anomaly); needs multi-sample scoring, recorded as-is |
| LightGBM 4.7.0 | active-qualified | CPU | I4 slice (#240): MAE 340.86 bps, `adds_marginal_value=false`, 2 abstentions, p50 13 ms, 524 MiB RSS (roadmap); quant-quality diagnosis: rejected *for promotion* (NR-2026-12-10-01/02), retained as incumbent baseline | Keep as structured baseline — incumbent by role, not by alpha claim. CatBoost and XGBoost are deferred, unevaluated challengers (no measurement exists in-repo); neither displaces LightGBM without the ablation protocol below |
| FinBERT-MiniLM (`9mark9/finbert-minilm-sentiment@fdbfec0c`) | active-qualified | CPU | Phase-0 macro-F1 0.9722 at 120.15 items/s; I4: 12/12 fixture agreement, 34.6 ms/headline, 505 MiB RSS (roadmap) | Keep as fast sentiment primary — ties larger rivals on measured fixtures at a fraction of their size/latency |
| BGE-small-en-v1.5 (`BAAI/bge-small-en-v1.5@5c38ec7`) | active-qualified | CPU default; CUDA when GPU already leased | #286 (merged) fail-closed Embedder port on main; #308: 0.418 s CPU vs 0.051–0.101 s CUDA per 100 texts (batch 32), cosine ≥0.999999 vs CPU | Keep — sole local embedding model. Embedding challengers are deferred and unevaluated. Index-version rule: any embedding-model change creates a new index version and a full re-embed; vectors from two models are never mixed in one index |
| ReferenceDecisionAdapter (`src/advisorai/decision/__init__.py`) | reference | local, deterministic (no weights) | #313 (merged): only qualified local `DecisionModelPort` backend today; gate-fail → ABSTAIN, gate-pass → FLAT by default, 0 ms, $0 | Keep — the qualified local decision backend. This, not "Laya", is what runs locally |
| Deterministic baselines (naive, drift, seasonal-7, linear) | reference | CPU | Phase-0 mandatory baselines, all measured (`configs/models/phase0_local_roster.json`) | Keep — every challenger is scored against these; seasonal-7 (MASE 5.8996) remains the bar TTM-R2 alone beat |
| TSPulse (`ibm-granite/granite-timeseries-tspulse-r1@2e64fcdc`) | reference | CPU | Phase-0 qualified: six finite features over 24 cases, 11.1 ms/batch, 511 MiB RSS; price forecasting prohibited by role | Keep as feature/regime reference only. First candidate for ablation-demotion testing (below) — no role in the smallest effective roster requires it |
| ModernFinBERT (`tabularisai/ModernFinBERT@6c6de83`) | challenger | CPU | Phase-0 macro-F1 0.7645 (20.6 items/s); I4: 12/12 tie with MiniLM but 598 MB weights, 3.7× latency, 1.7× RSS, zero measured gain (roadmap) | Challenger only, not qualified — training-data provenance review still outstanding. Re-evaluate on real labeled headlines before any primary role |
| finsentiment-deberta-v3 (`anabdd/finsentiment-deberta-v3-base@f2312de9`) | deferred | CPU (measured) | Phase-0 macro-F1 0.9889 (best measured, 22.3 items/s, 2,387 MiB RSS); I4: 12/12 tie, largest/slowest, dropped from active roster (roadmap) | Dropped from active — not rejected as measured (its phrasebank quality was highest). Re-admit only by beating FinBERT-MiniLM on a real labeled finance-sentiment set |
| Kronos-mini (`NeoQuasar/Kronos-mini@f4e68697`) | challenger | CPU (measured 2026-12-29); CUDA placement unmeasured | Phase-0 qualified, MASE 10.7781 (better than small on that bake-off); I4 CPU pass completed 2026-12-29 (`docs/evidence/kronos-mini-cpu-2026-12-29.*`): exact tensor match (80/80 model, 96/96 tokenizer), 3-seed sample-mean MAE 937.63 bps h21 vs naive 107.83 on the #240 window — worse than small (178.38) and base (#308 737.59/700.17) on this window, protocols noted in the evidence file | Challenger — no promotion; single-window synthetic evidence only, recorded as-is. Re-admission discussion requires multi-window, multi-sample evidence |
| Chronos-2 full (`autogluon/chronos-2@6008815`) | challenger | CUDA fp32 | #308: 110.08 bps / 466 MiB VRAM vs small 107.43 / 117 MiB | Challenger only — ~4.3× weights, no measured gain; must not replace small |
| Kronos-base (`NeoQuasar/Kronos-base@2b55474`) | rejected-as-measured | CUDA (measured) | #308 (single synthetic SPY window): fits (450 MiB VRAM fp32) but MAE 737.59/700.17 bps vs small 178.65 (~4× worse), 1.6–2.7× slower inference; Kronos CPU-path MAE instability also recorded in #308 anomalies | Rejected as measured on this pinned path — small stays. Re-admission requires multi-window, multi-sample evidence (register: deferred/Phase-9 trigger) |
| TTM-R3 (`ibm-granite/granite-timeseries-ttm-r3@ea17cfd`) | rejected-as-measured | CPU/CUDA fp32 (measured) | #308 via pinned granite-tsfm 0.3.12: non-finite in 2 of 4 runs, 1111.65–1195.77 bps when finite (~10–11× naive); supersedes the historical phase-0 "qualified challenger" row for this path | Rejected as measured — TTM-R2 stays. Re-admit only via a new preregistered multi-window trial after a version/feeding investigation |
| TabPFN-TS (`PriorLabs/tabpfn-time-series@a756ae3`) | deferred | CUDA (intended) | Phase-0: gated upstream acquisition returned 401, `waiting_for_user_acceptance`; register: license/terms review required before access | Deferred — not acquired, not admitted. No quality verdict exists |
| TimesFM 2.5 / TimesFM 3 (`google/timesfm-3.0-pytorch@297aa8f8`) | deferred | CPU (measured research-only) | Register: TimesFM 2.5 ADOPTED-IN-PLAN for the I4 comparison; TimesFM 3 DEFERRED isolated challenger, PR #205 research-only (`model_runtimes/timesfm3-research/`). Owner-waived research run (roadmap, 2026-12-11): 1.32 GB safetensors, peak RSS 2,877 MiB, load+predict 6.88 s CPU, MAE 110.61 bps on the single #240 window (between Chronos-2-small 107.43 and TTM-R2 153.16); NR-2026-12-11-09 records "rejected *for promotion*" in that scope | **Deferred-pending-fit, not rejected** — performant when it fits (competitive single-window MAE at 2.9 GiB RSS), but the fit/license measurement on qualified windows is still outstanding and TimesFM 3 weights carry a separate non-commercial license: research use only, no production/commercial use. Reopen: multi-window + forward preregistered evidence under a permitted license, with peak RAM/VRAM/load measured against the 8 GB/16 GB envelope |
| ProsusAI/finbert | deferred (inactive/superseded) | — | Runbook above: replaced by ModernFinBERT as the BERT-family candidate; not downloaded, not scheduled | Inactive — retained only for historical evidence ids. Not a measured rejection |

### Decision models and remote routes

| Model / route | Status | Placement | Evidence pointer | Marginal-value verdict |
|---|---|---|---|---|
| Laya | placeholder | — | #313: planning-placeholder name only (architecture doc, register, ADR 0009, Phase-5 plan); **no `LayaAdapter` class, checkpoint, registry entry, or artifact exists in `src/`**. Register: PROTOTYPE/EXPERIMENT, shadow-only, no admission implied | **NOT IMPLEMENTED.** Do not cite Laya as a running model. The qualified local backend is `ReferenceDecisionAdapter` (above); remote input is advisory-only per #313 (below) |
| Kev | placeholder | — | Register: PROTOTYPE/EXPERIMENT, "NOT PRESENT or admitted unless separately evidenced" | Not present — same typed-port qualification gate as Laya before any claim |
| Jev | deferred | — | Register: REQUIRES-MORE-INFORMATION; no official API assumed | Deferred — no adapter plan until provider identity/terms/pricing are authoritative |
| `RemoteDecisionAdapter` over `meta/muse-ember-1.1:free` / `nvidia/nemotron-3.5-super-vl:free` | challenger (advisory route) | remote gateway, $0-verified per call | #313 hybrid benchmark (n=4 packets, 6 dispatched calls, all $0): muse 1/3 schema-valid, super-vl 2/3; both schema-failed on the conflicting-evidence packet; gate-fail → ABSTAIN with zero dispatch by construction. Recommendation: local by default, remote only as a gated advisory second opinion, never remote-as-primary, never both-by-default | Advisory challenger — output never replaces the local proposal; disagreement is flagged for review. Remote opinion on hard packets remains unproven |
| `meta/muse-ember-1.1:free` (gateway TEXT route) | active-qualified (bounded) | remote gateway | #291 (merged): T1/T3 PASS, T2 unproven (`blank_content`); dated-snapshot resolution verified (#290) | Active default for council/smoke/research at L1–L2; not yet qualified for reasoning-formatted roles |
| `nvidia/nemotron-3.5-super-vl:free` | active-qualified (bounded) | remote gateway | #291: only candidate passing all three qual tasks — proven first fallback | Keep as first recorded fallback |
| `openrouter/free` / pinned `nvidia/nemotron-3-ultra-550b-a55b:free` | challenger | remote gateway | #291: T1 PASS via dated ultra snapshot; T2/T3 fast-429 | Third fallback — identity rotates to dated snapshots, recorded per call |
| `liquid/lfm-3-1.7b:free` | deferred | remote gateway | #291: both attempts fast-429, no quality sample | Inconclusive — do not list ahead of proven candidates |
| `nvidia/nemotron-3.5-lightning:free` | deferred | remote gateway | #291: preflight-clean, untested (call budget exhausted); catalogue-verified free (`configs/models/model-catalogue-summary.json`) | Candidate for the next bounded qualification pass |

### Smallest effective active roster

The smallest roster that currently covers every distinct role without
duplication is six active-qualified models plus the deterministic local
decision backend:

1. **Chronos-2-small** — probabilistic forecasting (CUDA fp32).
2. **TTM-R2** — independent temporal control / cross-family check (CPU fp32).
3. **Kronos-small** — OHLCV/K-line forecasting (CUDA fp32).
4. **LightGBM** — structured/tabular baseline (CPU).
5. **FinBERT-MiniLM** — financial sentiment (CPU).
6. **BGE-small-en-v1.5** — local embeddings (CPU default, CUDA when leased).
7. **`ReferenceDecisionAdapter`** — typed local decision (deterministic, no weights).

Deterministic baselines (naive/seasonal-7) and TSPulse are reference
comparators retained for scoring, not members of the smallest effective
roster. Every other name above is a challenger, deferred, rejected as
measured, or a placeholder, and must not be described as running fabric.

### Ablation protocol for future removals

No roster member is demoted on a single synthetic window. Before any
removal or replacement (including CatBoost/XGBoost vs LightGBM and any
embedding challenger):

1. **Preregister** the window set (multi-window, point-in-time frozen
   snapshot), horizons, role metric (MAE/coverage for forecasts, macro-F1
   for sentiment, retrieval agreement for embeddings), and the demotion
   threshold — before running.
2. **Run with/without** the candidate on identical inputs, against both the
   deterministic baselines and the remaining roster; stochastic models
   (Kronos, Chronos sampling) require multi-sample scoring, not one seed.
3. **Measure system-level incrementality**: change in typed council/decision
   evidence and net decision utility after costs (roadmap I4 test 2), plus
   latency, peak RAM/VRAM, load time, and failure/non-finite rate per run.
   Integration value and alpha are reported separately — a model can stay
   for integration/diversity value with no alpha claim, and says so.
4. **Demote only if** the candidate shows no marginal contribution across
   the preregistered windows *and* fills no unique role (cf. TTM-R2's
   control role, Kronos-small's OHLCV role). Safety failures (non-finite
   outputs, dtype faults such as TTM-R2 fp16) are quarantined immediately
   without waiting for ablation — that is a fault stop, not a demotion.
5. **Embeddings follow the index-version rule**: an ablation that changes
   the embedding model must rebuild the index under a new version and
   re-embed (`model_runtimes/` pins make the change auditable); mixed-model
   indexes are invalid evidence.
6. **Preserve the record**: demoted models keep their evidence pointers in
   this inventory with the new status and date; re-admission uses the same
   protocol symmetrically. Roster JSON (`configs/models/phase0_local_roster.json`)
   changes only via a measured, dated addendum — never silently.

## Correction (2026-12-11) — TTM-R3 rationale superseded by #320; status unchanged

Dated correction to the TTM-R3 row above (status: **rejected-as-measured —
unchanged**). The #308 rationale recorded there ("non-finite in 2 of 4
runs, 1111.65–1195.77 bps when finite, ~10–11× naive") is superseded in
cause by #320 (merged `59bd0da3abbdd519005ac8fe7e33178f3d89fd59`):
the #308 harness loaded the `decompose=true` TTM-R3 checkpoint with
`TinyTimeMixerForPrediction` — **0/468 tensors matched**, so
randomly-initialised weights (redrawn per load) were evaluated, which
explains the CPU non-finite intermittency. This was a **harness class
error, proven**, not a model failure. With the library-supported
`TinyTimeMixerForDecomposedPrediction` the checkpoint loads 468/468,
deterministic and finite 9/9 — but only at native h30 (extending
`prediction_length` to 32 fails head load), and it is worse than
TTM-R2-h30 in 3/3 windows. R3 therefore remains rejected-as-measured on
the corrected path; TTM-R2 stays. No roster membership change.

Related #320 multi-window outcome (for the record; no status change):
Kronos-base > Kronos-small relatively (re-admission bar met — direction
2/3, path-rank 3/3, MAE 3/3), but neither beats naive-flat reliably
(base 3/9, small 1/9 forecasts beats; direction ≈ chance) — **no
champion admitted**. If a Kronos challenger slot is kept, it should be
base, evaluated with sample-averaged forecasts. Chronos-2-small and
TTM-R2 retained.
