# RD-Agent spike verdict memo — I7 item 5 (2026-12-10)

**Verdict: DEFER (do not keep in the active plan; do not drop permanently).**
The RD-Agent *discovery* loop was not tested — it cannot run without
credentialed LLM chat + embedding models, which are absent here by policy
(no sourced secrets, no paid calls). The credential-free slice that does
run adds evaluation plumbing AdvisorAI already has, at ~3× the wall-clock
of the manual loop on the same budget. Strategy quality of RD-Agent
proposals is **untested**, neither rejected nor supported. Framework
feasibility *with* credentials remains an open question with a bounded,
costed proposal below (§4).

Preregistration (written before candidate runs):
[rdagent-spike-preregistration-2026-12-10.md](rdagent-spike-preregistration-2026-12-10.md).
Runner: `scripts/run_i7_rdagent_spike.py`. Tests:
`tests/native_delivery/test_i7_rdagent.py`.

## 1. Feasibility evidence (upstream metadata + real install)

| Fact | Evidence |
|---|---|
| Upstream | microsoft/RD-Agent, MIT (GitHub license API), `rdagent==1.0.0` on PyPI (wheel 1,443,053 B), Python >=3.10; upstream CI well-tested on 3.10/3.11 |
| Install (isolated, measured) | `uv venv --python 3.11 /tmp/rdagent-spike-venv` + `uv pip install rdagent==1.0.0`: **1.6 GiB venv** (1.7 GiB after `pandas==2.2.3` + pytest), ~22 s wall with warm uv cache. No torch (optional extra, absent). |
| Dry-run vs shared Qlib venv | Against `/tmp/i7-clean` (739 MiB, pyqlib spike env): resolves 285 packages, would install **189**, download 150, uninstall 3. RD-Agent pins `pydantic-ai-slim==1.66.0` and pulls `mlflow==3.18.0` (vs Qlib spike's pinned 3.18.1), `streamlit`, `selenium`, `kaggle`, `prefect`, `langchain`, `datasets`, Azure SDKs. **Not installed into i7-clean** — would mutate a verified env for a deferred capability. |
| Docker | Daemon present (`docker info` ok, Docker 29.8.1). Upstream docs: Docker is the recommended execution env for generated factor/model code (`QTDockerEnv` runs `qrun` in a container); conda is the alternative. The Qlib runner was not exercised end-to-end (needs a Qlib provider dataset + container image with qlib/torch — see blockers). |
| LLM needs (core loop) | `LLM_SETTINGS`: backend LiteLLM, default `chat_model=gpt-4-turbo`, `embedding_model=text-embedding-3-small`, `openai_api_key=""`. Hypothesis generation, CoSTEER factor/model coding, `FactorCodeEvaluator`, `FactorOutputFormatEvaluator`, `FactorValueEvaluator`, `FactorFinalDecisionEvaluator`, and the feedback summarizer all call `APIBackend` chat/embedding completions. No key env var (`OPENAI_API_KEY`, `CHAT_MODEL`, `EMBEDDING_MODEL`, `DEEPSEEK_API_KEY`, `AZURE_API_KEY`, `LITELLM_PROXY_API_KEY`) is set in the agent env (presence checked by name only; nothing sourced). |

**Precise blocker (probed, no paid call made):** calling
`FactorValueEvaluator.evaluate` on a 10-row frame attempted a LiteLLM
completion, failed with `Missing credentials. Please pass an api_key …
or set OPENAI_API_KEY`, retried 10 times, and raised
`RuntimeError: Failed to create chat completion after 10 retries`.
The credential check fires before any provider accepts work, so this
probe cost $0 and used no secret. The spike script's probe is
settings-only (no completion issued).

**Second blocker (version skew, measured):** with the resolved
`pandas==3.1.2`, `import QlibFactorRunner` fails —
`pandarallel` 1.6.5 cannot import `ExpandingGroupby` from pandas 3.x.
Pinning `pandas==2.2.3` in the spike venv fixes the import and
`deduplicate_new_factors` works (drops an exact-duplicate column, keeps a
novel one). Upstream `requirements.txt` leaves pandas unpinned, so a
fresh `pip install rdagent` today lands on the broken combination.
Deviation from preregistration, logged here: the spike venv carries
`pandas==2.2.3` (+ pytest for tests); all other versions are the
resolver's.

**Third blocker (data/runner chain for a real quant run):**
`QlibFactorRunner.develop` → `QlibFBWorkspace.execute` → Docker/conda
`qrun` against a Qlib provider URI (upstream default
`~/.qlib/qlib_data/cn_data`, CSI300/`SH000300`, 2008–2022, PyTorch
`GeneralPTNN`). Running it AdvisorAI-side means overriding provider,
universe, benchmark and splits to the approved frozen snapshot and
withholding the final window from the loop — none of which was
attempted here because the LLM gate blocks first.

## 2. Credential-free bounded run (same fixture, same budget, same costs)

Labeled SYNTHETIC fixture (30 symbols × 600 days, seed 20261210, planted
`z(mom10/vol20)` signal), 16 preregistered candidates, search
t∈[63,399) with t=399 purged, step t∈[400,599), top-quintile long-only,
5 bps per unit turnover, compounded returns. Two independent runs
byte-identical metrics; manual loop also reproduced identically in the
shared venv.

| Loop | Wall | Peak RSS (ru_maxrss) | Search-best | Step (compounded net) |
|---|---|---|---|---|
| Manual (script pandas/numpy) | 6.1 s / 6.6 s | 551,020 / 542,816 KiB | `px_dev_ma20` (search rank IC 0.1147; planted `mom10_div_vol20` 0.1126) | +45.96% net (gross +51.46%, costs 370 bps summed over 199 days, mean turnover 0.372 units/day, step rank IC 0.1158) |
| RD-Agent non-LLM slice (6 evaluators × 16 + dedup, then shared evaluator) | 21.0 s / 18.1 s | 551,020 / 542,816 KiB (peak unchanged — pandas/imports dominate) | same `px_dev_ma20` | **identical** (+45.96%) |

Findings, honestly scoped:

- All 16 candidates passed all six non-LLM evaluators (inf / single-
  column / daily-datetime / missing / equal-value / correlation-self).
  These are format sanity checks, not quality evidence, and the
  correlation/identity checks used each candidate as its own ground
  truth inside CoSTEER-shaped calls — disclosed here, not a discovery
  result.
- `deduplicate_new_factors` (upstream, pandas 2.2.3) dropped **nothing**
  vs the search-best factor: its 0.99 correlation threshold only removes
  near-exact duplicates. Useful plumbing, marginal value as-is.
- The planted form did **not** win selection (`px_dev_ma20` edged it on
  the search window) — the fixture validates evaluator plumbing, not
  anyone's discovery ability. No strategy claim of any kind.
- The RD-Agent slice costs ~3× manual wall-clock for identical output,
  because it evaluates the same candidates three ways. Its value would
  have to come from the LLM loop proposing candidates the manual grid
  misses — exactly the part that did not run.

Tests: shared venv `5 passed, 4 skipped`; spike venv `9 passed`
(`tests/native_delivery/test_i7_rdagent.py`).

## 3. Where RD-Agent would fit (boundaries, if ever kept)

- **Alpha Team / Qlib adapter (E4):** the only sanctioned home —
  `docs/plans/alpha-team-extension.md` already assigns RD-Agent to the
  Qlib adapter as bounded automation. It would emit
  `CandidateFactorArtifact` / `ExperimentArtifact` only; finalists replay
  through canonical NautilusTrader. It must never own data truth,
  universe, benchmark, splits, risk, or execution.
- **Research Brain (I6):** RD-Agent's trace/knowledge-base is a
  competing experiment memory. If used, its trials must be exported to
  the canonical registry and the RD-Agent workspace treated as a
  disposable cache — not a second source of truth.
- **Hermes (I6):** Hermes owns sandboxed human/paper-method → code
  transcription under AdvisorAI policy. RD-Agent's CoSTEER executes
  LLM-generated code via Docker/`qrun`; running both builders without a
  boundary would create two competing code-execution authorities.
  RD-Agent generated code would need the same sandbox/Phase-8 gate and
  parent replay Hermes candidates already get.
- **PydanticAI council / orchestration:** RD-Agent ships its own loop
  (`RDLoop`, Prefect-optional, mlflow logging). AdvisorAI scheduling
  must own the loop invocation, budgets, and stopping; RD-Agent's
  internal loop is a subroutine inside the adapter, never an
  orchestrator. Its `pydantic-ai-slim==1.66.0` pin also collides with
  the council's pinned stack — another reason to keep it out of the
  shared venv.

## 4. Bounded experiment proposal (only if the owner wants the credentialed test)

Preconditions: a credentialed LLM route qualified through the existing
gateway (I4) with an explicit per-experiment spend cap; pandas pinned
<3 (or upstream fixed); Qlib provider built from the frozen snapshot
with the final window withheld from the loop.

- Budget: ≤20 factor proposals, ≤2 h wall, ≤$25 LLM spend (owner-set
  cap; abort on cap, not on success), search window only, all trials
  and rejections retained, future-data read attempt must be refused.
- Success criterion (preregistered): ≥1 RD-Agent-proposed candidate
  beats the manual-grid best on the *step* window net of identical
  costs by a preregistered margin, then survives independent
  NautilusTrader replay. Anything less = keep deferred.
- Cost of the test itself: ~1.7 GiB isolated venv + Docker image build;

```bash
uv venv --python 3.11 /tmp/rdagent-spike-venv
uv pip install --python /tmp/rdagent-spike-venv/bin/python rdagent==1.0.0 pandas==2.2.3
/tmp/rdagent-spike-venv/bin/python scripts/run_i7_rdagent_spike.py  # credential-free slice
```

## 5. Verdict

**DEFER.** Evidence: (a) core loop provably blocked without credentials
($0 probe, `Missing credentials` after 10 retries); (b) 1.7 GiB isolated
footprint with shared-venv conflicts (mlflow 3.18.0 vs pinned 3.18.1,
unpinned pandas breaking its own runner import); (c) credential-free
slice reproduces the manual loop exactly at ~3× wall-clock with no
added candidate quality. This is **not** a rejection of RD-Agent's
discovery quality — that was never measured. Revisit only via §4, or
if upstream pins pandas and ships a maintained release. I7 stays OPEN.
