# karpathy/autoresearch evaluation for AdvisorAI finance research (2026-12-11)

**Status: decision memo only — no code, no dependency, no promotion. I7 stays
OPEN; Alpha Team authority unchanged.** This memo records whether the
autonomous experiment loop in [karpathy/autoresearch](https://github.com/karpathy/autoresearch)
should be adopted, adapted, or rejected for AdvisorAI factor research, and
sketches how a future, separately approved slice would integrate it. A
"keep" in the upstream loop is an experiment outcome, never a promotion;
nothing here authorizes orders, credentials, canonical writes, or live capital.

**Overall verdict (register vocabulary): `PROTOTYPE/EXPERIMENT`, method only.**
Adopt the loop's *methodology* (frozen harness, one editable candidate surface,
fixed per-trial budget, keep/discard log including crashes) under
finance-specific guards the upstream lacks; reject the upstream code, runtime,
and LM training workload. Reimplement the loop in AdvisorAI idiom behind
existing owners; do not vendor or import upstream code (see License).

## 1. Upstream snapshot inspected

| Fact | Value |
|---|---|
| Repository | `https://github.com/karpathy/autoresearch` (default branch `master`) |
| Clone inspected | `~/advisorai-external/autoresearch` (outside this repo; not a dependency) |
| Commit | `228791fb499afffb54b46200aca536f79142f117` ("Merge pull request #342", 2026-03-25) |
| GitHub `pushed_at` at inspection | 2026-03-26; HEAD unchanged since — inspection is of a quiet tree, not a moving target |
| Files that matter | `README.md` (92 lines), `program.md` (114), `prepare.py` (389), `train.py` (630), `pyproject.toml` (27), `analysis.ipynb` (247) — no tests, no CI config in the tree |
| Dependencies | `pyproject.toml:7-17` — PyTorch 2.9.1 pinned (`torch==2.9.1`), `kernels`, `rustbpe`, `tiktoken`, `pyarrow`, `requests`; Python ≥3.10 (`pyproject.toml:6`) |

All upstream line references below are to this commit.

## 2. What upstream actually does (file-level facts)

### 2.1 Three-file contract

- `README.md:11-17`: the repo "only really has three files that matter" —
  `prepare.py` (fixed constants, one-time data prep, dataloader, evaluation;
  "Not modified"), `train.py` ("the single file the agent edits… Everything is
  fair game"), and `program.md` (agent instructions; "edited… by the human").
- `README.md:17`: training runs for a **fixed 5-minute wall-clock budget**
  (excluding startup/compilation); the metric is **val_bpb** (validation bits
  per byte, lower is better, vocab-size-independent).
- `program.md:25-33` restates the boundary as rules: the agent **CAN** modify
  only `train.py`; it **CANNOT** modify `prepare.py`, install packages, or
  modify the evaluation harness (`evaluate_bpb` in `prepare.py` is "the ground
  truth metric"). The goal is simply the lowest val_bpb within budget.
- `train.py:26` enforces the import side of that contract in code:
  `from prepare import MAX_SEQ_LEN, TIME_BUDGET, Tokenizer, make_dataloader, evaluate_bpb`.

### 2.2 Frozen harness and split protection in `prepare.py`

- Constants are pinned at the top and labelled "fixed, do not modify":
  `MAX_SEQ_LEN = 2048`, `TIME_BUDGET = 300`, `EVAL_TOKENS = 40 * 524288`
  (`prepare.py:26-32`).
- The validation shard is **pinned** (`VAL_SHARD = MAX_SHARD`,
  `prepare.py:43-44`) and **excluded from training**: the tokenizer iterator
  yields documents "from training split (all shards except pinned val shard)"
  (`prepare.py:125-126`), and `_document_batches` filters the val path out of
  the train split while serving only that path for `val` (`prepare.py:259-263`).
- `evaluate_bpb` (`prepare.py:343-365`) is headed "Evaluation (DO NOT CHANGE —
  this is the fixed metric)" (`prepare.py:339-341`): fixed `MAX_SEQ_LEN`,
  fixed `EVAL_TOKENS` budget, special tokens excluded from both sums, returns
  `total_nats / (log 2 · total_bytes)`. `train.py` calls it once at the end
  (`train.py:613`).

Limits of that protection (matters for §4): the *same* pinned val shard is the
selection metric for every trial, indefinitely. There is no sealed test set,
no purge/embargo concept, no trial-count accounting, and the boundary is a
convention the agent is told not to cross — `train.py` runs on the host with
full file access, so nothing in code stops a modified `train.py` from reading
the val shard directly. The README agent setup even instructs the user to
"disable all permissions" (`README.md:44`).

### 2.3 Fixed time budget mechanics in `train.py`

- Schedules are functions of `progress = training_time / TIME_BUDGET`
  (`train.py:516`, `train.py:555`).
- The first 10 steps are excluded from accumulated training time
  (`train.py:578-579`) so warmup/compilation is not counted; the loop breaks
  only when `step > 10 and total_training_time >= TIME_BUDGET`
  (`train.py:602-604`). Reported `total_seconds` still includes startup
  (`train.py:624`), and `program.md:23` describes the same semantics ("5
  minutes (wall clock training time, excluding startup/compilation)").
- Fast fail: NaN loss or loss > 100 exits immediately (`train.py:569-572`).
- `program.md:108` adds the outer guard: a run exceeding ~10 minutes is killed
  and treated as discard/revert.
- Fixed budget is the comparability device: "you can expect approx 12
  experiments/hour and approx 100 experiments while you sleep" (`README.md:64`,
  `program.md:114`), and results are comparable *on the same machine* precisely
  because they are not comparable across machines (`README.md:64`).

### 2.4 Experiment loop, logging, keep/discard (`program.md`)

- **Setup** (`program.md:7-17`): agree a dated run tag, create branch
  `autoresearch/<tag>`, read the three files, verify `~/.cache/autoresearch/`
  data, initialize `results.tsv` with just the header. First run is always the
  unmodified baseline (`program.md:39`).
- **Loop** (`program.md:94-108`): inspect git state → hack `train.py` → `git
  commit` → run `uv run train.py > run.log 2>&1` → grep `val_bpb:`/`peak_vram_mb:`
  from the log → record in TSV → **if improved (lower), keep the commit and
  advance the branch; if equal or worse, `git reset` back**. Crashes: fix dumb
  typos and re-run, or log `crash` and move on (`program.md:110`).
- **Log format** (`program.md:66-88`): tab-separated `commit, val_bpb,
  memory_gb, status, description`; short (7-char) git commit per trial; crashes
  recorded as `0.000000 / 0.0 / crash`; status ∈ {`keep`, `discard`, `crash`}.
  `program.md:102` explicitly says **do not commit `results.tsv`** — leave it
  untracked. `analysis.ipynb` then reads this TSV to compute keep rate, the
  running-best frontier, and per-keep deltas.
- **Keep rule nuance**: upstream has *no numeric minimum-improvement delta* —
  any lower val_bpb keeps (`program.md:103`). The only brake is qualitative:
  the simplicity criterion (`program.md:37`) — weigh complexity against
  improvement magnitude; a 0.001 gain for 20 lines of hacky code is "probably
  not worth it", equal-result simplification is a keep.
- **Soft resources**: VRAM is a soft constraint (`program.md:35`); there is no
  cost, wall-clock-beyond-the-run, or API-spend accounting.
- **"NEVER STOP"** (`program.md:112`): once started, the agent must not pause
  or ask the human; it runs indefinitely until manually stopped. This is an
  explicit upstream design choice and is **rejected** for AdvisorAI (§4).

## 3. License verdict

- `README.md:90-92` states the license as **MIT**.
- However, at commit `228791f…` the tree contains **no `LICENSE`/`COPYING`
  file** (`git ls-files` lists only `.gitignore`, `.python-version`,
  `README.md`, `analysis.ipynb`, `prepare.py`, `program.md`, `progress.png`,
  `pyproject.toml`, `train.py`, `uv.lock`), and the GitHub API reports
  `"license": null` for the repository.

**Verdict: treat upstream as MIT-*claimed* but license-text-absent.**
`MIT` in a README without the license text or an SPDX assertion is not a
sufficient basis to vendor, copy, or redistribute upstream code into
AdvisorAI — and there is no need to: the reusable asset is a *method* (a loop
shape and a log schema), which we reimplement in AdvisorAI idiom. If a future
slice ever wanted a specific upstream component verbatim, it must first obtain
or pin the actual MIT text (or upstream confirmation) at an exact revision and
pass the register's common qualification contract
(`docs/reference/technology-decision-register.md:49-73`). Until then:
**no upstream code import, no vendoring, reference/clone inspected externally
only.** Data terms are separate anyway: upstream trains on a Hugging Face
dataset shard (`prepare.py:41`) — nothing about that data is reusable here.

## 4. Adopt / adapt / reject

### 4.1 Adopt — methodology, mapped onto existing AdvisorAI owners

| Upstream element (source) | AdvisorAI adoption |
|---|---|
| Frozen harness: data prep, dataloader, evaluator in a file the agent cannot modify (`README.md:13`, `prepare.py:339-365`, `program.md:28-31`) | Freeze the already-preregistered evaluation: the #276 accounting (weekly signals, next-open execution, Top20, 5 bps, compounded) on dev folds 2016–2022, held in a module whose identity/hash is recorded per experiment (see `simple-baselines-preregistration-2026-12-11.md` §1–3, `paper-code-demonstrator-2026-12-11.md`). The candidate surface never imports the evaluator's internals beyond a typed scoring call. |
| Single editable candidate surface (`train.py` only, `README.md:14`, `program.md:26`) | **Factor code only**, inside the existing restricted DSL / `CandidateFactorArtifact` boundary (`docs/plans/alpha-team-extension.md` "Research and experiment policy": approved operators only; no arbitrary Python/`eval`/imports/network in candidate code). One candidate = one trial. |
| Fixed per-trial budget, wall clock (`README.md:17`, `prepare.py:31`, `train.py:602-604`) | Fixed per-trial budget = **wall time + model/API calls + candidate-execution CPU/RAM**, all preregistered before the run and hard-killed (the paper-code demonstrator's counted-calls + hard-kill pattern). Budget values are set in the future slice's preregistration, not here. |
| Keep/discard by preregistered metric (`program.md:33`, `program.md:103-104`) | Keep = passes the preregistered gate (e.g. the #276 gate: pooled rank IC ≥ 0.02 **and** fold-majority vs EW buy-and-hold net **and** the min-improvement delta in §4.2). "Keep" advances a candidate to *validation proposal* only — never promotion (§4.2, no-promotion guard). |
| Simplicity criterion as tie-break (`program.md:37`) | Retained, but subordinate: it breaks ties *after* the statistical gate, never overrides it. Deleting code for equal-or-better metric is a keep; complexity must be justified in the trial description. |
| Complete trial log incl. crashes (`program.md:66-88`, `program.md:110`) | Every trial — keep, discard, crash, timeout — becomes an `ExperimentArtifact` in the Research Brain registry (`src/advisorai/research/registry.py:45` `ResearchRegistry`; artifact schema in `src/advisorai/research/cards.py`), linked paper → hypothesis → candidate → experiment → validation. Crashes are first-class rows with the failure reason, and feed the negative-results log. This is strictly stronger than upstream's untracked TSV. |
| Git-commit per trial (`program.md:98`, `program.md:74`) | Adapted: the candidate's content hash (and, in a dedicated experiment branch/worktree, its commit) is recorded in the `ExperimentArtifact`. Branch advance/reset (`program.md:103-104`) is **rejected as a mechanism** on any shared/main tree — trials are immutable registry records; "advance" is a registry state, not a `git reset`. |
| Baseline first run (`program.md:39`) | Retained: each mission's first trial re-runs the preregistered baseline (e.g. mom12_1 under #276 accounting) as a same-run sanity anchor, exactly as the demonstrator cross-checked against #276. |
| Log-minimal output discipline (`program.md:99-101`: redirect to `run.log`, grep the metric) | Retained in spirit: candidate/Hermes output goes to bounded artifacts, not agent context; only the typed metric summary returns. |

### 4.2 Adapt — finance-specific guards upstream lacks

Each guard below exists because finance breaks upstream's implicit assumptions
(stationary iid data, a val set you can re-query forever, free "keep on any
improvement" statistics).

1. **Sealed/consumed windows.** 2023+ is CONSUMED/VIEWED (used by #242/#259/#263/#264
   and declared in `simple-baselines-preregistration-2026-12-11.md` §1) and is
   excluded *before reads*, not merely excluded from scoring — the demonstrator
   truncated the provider to ≤2022-12-31 before any price read
   (`paper-code-demonstrator-2026-12-11.md` "Data/evaluation"). Upstream's pinned
   val shard (`prepare.py:43-44`) is the toy version of this; AdvisorAI needs
   the stronger fail-closed form, enforced by the frozen harness, not by the
   agent's good behaviour.
2. **Purging/embargo.** Fold boundaries must respect the label horizon: under
   #276/#263 accounting (horizon label `Ref($open,-6)/Ref($open,-1)-1`, ≥6-day
   purged yearly folds), train/valid/test labels must be fully observed before
   the next split starts. The future preregistration states purge and embargo
   per horizon explicitly; a trial harness that cannot prove it fails closed.
3. **Multiple-testing control across trials.** Upstream keeps on *any*
   improvement over an unbounded number of trials (`program.md:103`, `program.md:112`)
   — in finance that manufactures false discoveries. AdvisorAI adaptation:
   the keep threshold **tightens with trial count** (trials attempted, including
   crashes and discards, all count), and the mission preregisters the adjustment
   method (e.g. Bonferroni-style per-trial alpha, or a deflated-Sharpe/
   false-discovery procedure) plus a **minimum-improvement delta** on the primary
   metric. The exact method/values are a deliverable of the future slice's
   preregistration; the principle — best-of-N is not evidence — is decided here.
4. **Survivorship labeling.** The current 105-ticker provider is present-day,
   0-delisted, HIGH survivorship bias (carried from #262/#276 into every results
   table). Every trial record inherits that label verbatim; no metric from this
   universe may be quoted without it, and no loop output can silently upgrade
   the universe claim.
5. **No promotion authority.** Generation, evaluation, and promotion stay in
   separate processes/permissions (`alpha-team-extension.md` boundary rules 4–6).
   A loop "keep" produces a `ValidationReport` proposal at most; promotion
   requires the separate `PromotionDecision` with human approval where the
   policy demands it. The loop cannot relax a RiskKernel limit, touch OMS, or
   write canonical stores.
6. **Candidate sandbox (Hermes bwrap).** Candidate code executes only inside
   the existing bubblewrap posture used by the demonstrator
   (`scripts/run_paper_code_demonstrator.py:386-423`: `--unshare-all`, no
   `--share-net`, cap-drop ALL, `--clearenv`, ro-binds, timeout) with an
   AdvisorAI-side AST allowlist check before execution and no credentials in
   scope (the loopback proxy pattern holds keys outside the sandbox). This
   replaces upstream's "disable all permissions" host execution
   (`README.md:44`) — the single most important security adaptation.
7. **Cost realism.** Metrics are net of the preregistered cost model (5 bps
   equity under #276 accounting, next-open fills, compounded) with turnover
   reported per trial. Upstream's VRAM-soft-constraint (`program.md:35`) has no
   analogue that may waive costs: a gross-only improvement is a discard.
8. **Bounded mission, explicit stop.** Upstream's `NEVER STOP`
   (`program.md:112`) is rejected. A mission has a preregistered maximum trial
   count and wall budget, a human stop signal, and an expiry; running out of
   ideas ends the mission with a written verdict, it does not license
   improvising new search space mid-run.

### 4.3 Reject

| Element | Reason |
|---|---|
| LM training workload itself (`train.py` GPT/Muon loop, `prepare.py` BPE/tokenizer, HF climbmix data `prepare.py:41`) | Entirely orthogonal to factor research; single-NVIDIA-GPU requirement (`README.md:23`, `README.md:69`) also conflicts with the 16 GB / RTX 4060 8 GB workstation envelope in the register's qualification contract. |
| Vendoring/importing any upstream code | License text absent (§3); `torch==2.9.1`+`kernels`+`rustbpe` stack is dead weight here; the loop is ~100 lines of method, cheaper to reimplement correctly against AdvisorAI owners than to adapt foreign code. |
| Untracked `results.tsv` as system of record (`program.md:102`) | Untraceable, unqueryable, lossy on crash (zeros overwrite real partial metrics). The registry + negative-results log already supersede it. |
| `git reset`-as-discard / branch-advance mechanics (`program.md:103-104`) | Destroys trial history by design; incompatible with immutable, replayable trial accounting (`alpha-team-extension.md` rule 3). |
| Keep-on-any-improvement with no delta and no trial-count adjustment (`program.md:103`) | Multiple-testing false-discovery machine in finance (§4.2.3). |
| Reusing one validation set for unlimited adaptive selection | Upstream's pinned val shard queried by every trial (`prepare.py:43-44`, `program.md:112`) is adaptive overfitting waiting to happen; consumed-window + purge + trial-adjusted gates replace it. |
| Host execution with permissions disabled (`README.md:44`) | No sandbox, full host file/network access for generated code — unacceptable next to credentials and canonical stores. |
| `NEVER STOP` autonomous-until-interrupted operation (`program.md:112`) | Unbounded spend/compute, no mission boundary, no human checkpoint (§4.2.8). |

## 5. Integration sketch (future slice; not implemented here)

The loop, reimplemented against existing owners. Each component named in the
assignment maps to a current AdvisorAI owner — no new runtime is introduced.

```text
Mission preregistration (frozen harness hash, metric+gate+delta,
  trial budget, max trials, adjustment method, windows, expiry)
        │
        ▼
Experiment Conductor (Prefect flow, I3) ── bounded, cancellable, retry-safe
        │  per trial:
        ├─ Hermes (I6/bwrap) proposes ONE factor candidate (DSL code only)
        ├─ AST allowlist + sandbox exec (no network, no secrets, timeout)
        ├─ Frozen #276 harness scores on dev folds 2016–2022 (2023+ unread)
        │     Hamilton feature graph (I3) supplies PIT features unchanged
        │     Qlib provider/screening (I7) supplies the frozen snapshot only
        ├─ Optuna (I7, if preregistered) searches hyperparams ONLY inside
        │     the same trial budget — loop trials and Optuna trials are one
        │     counted budget, not two
        └─ Verdict (keep/discard/crash) + delta vs gate → ExperimentArtifact
        ▼
ResearchRegistry (SQLite WAL) + negative-results log ── complete trial count
        │
        ▼  (finalists only, separate step)
Independent NautilusTrader replay (I1/I7) ── canonical event/cost model
        ▼
ValidationReport → PromotionDecision (human where required) ── loop stops here
```

| Component | Role in this design | Explicit non-role |
|---|---|---|
| Research Brain registries (`src/advisorai/research/registry.py`, `cards.py`) | System of record: `PaperCard → HypothesisCard → CandidateFactorArtifact → ExperimentArtifact → ValidationReport`; trial-count and crash accounting; lineage query | Not a trading authority; vector/wiki indexes stay derived retrieval only (ADR 0010) |
| Hermes + bwrap (`src/advisorai/research/hermes_builder.py`, `scripts/run_paper_code_demonstrator.py`) | Proposes candidate factor code in the restricted DSL; executes candidates in the no-network sandbox; counted model calls via ModelGateway/loopback proxy | Never evaluates its own candidate, never holds credentials, never runs the harness |
| Prefect (I3) | Durable, bounded trial orchestration: mission flow, per-trial tasks with timeouts/retries, idempotent artifact writes, hard kill at budget | No unbounded agent loop in Trade/Fast mode (`alpha-team-extension.md` owner table) |
| Hamilton (I3) | Versioned PIT feature DAG feeding candidates; graph is frozen per mission (a feature-graph change is a new preregistration, not a trial edit) | Candidates do not edit the active feature graph |
| Qlib (I7) | Frozen-snapshot provider/screening substrate and Alpha158 baseline context, exactly as in #263/#276 | Not the selection harness of record for loop trials; finalists still need canonical replay |
| Optuna (I7) | Optional preregistered hyperparameter search *inside* the counted trial budget, emitting native artifacts only (register: `ADOPTED-IN-PLAN`, Phase 9) | No test-set optimization; no separate uncounted trial budget (double-counting loophole closed) |
| NautilusTrader (I1) | Independent replay of finalists under the canonical event/cost/latency model, after the loop ends | Never inside the loop (too slow, and would blur generation/evaluation separation) |
| Frozen #276 harness | The `prepare.py` analogue: accounting, folds, gate — immutable per mission, hash-recorded per trial | Not importable/modifiable by candidates; 2023+ truncated before reads |

### Future slice outline (separate decision; nothing implemented by this memo)

1. Preregister one bounded mission: primary metric and gate (starting point:
   the #276 gate), min-improvement delta, trial-count adjustment method,
   max trials, wall/call budgets, windows, costs, expiry/stop rule.
2. Implement the conductor as a Prefect flow + registry writes, reusing the
   demonstrator's bwrap runner and #276 helpers by import (no copied
   accounting code — the #276 pattern).
3. Prove the guards with adversarial fixtures before any real candidate:
   a deliberately leaky candidate must be rejected, a 2023+ read attempt must
   fail closed, a crash must still produce a complete trial record, and the
   trial counter must tighten the keep threshold.
4. Run one mission; publish keep/discard/crash rates and the frontier exactly
   as `analysis.ipynb` does upstream — but from registry data, with adjustment
   applied. Any finalist goes to Nautilus replay under a new preregistration.

Open questions deliberately left to that slice: numeric delta and adjustment
method; whether the primary metric stays rank IC (with net as a secondary leg)
or moves; per-trial budget values on the target workstation; and whether
Optuna participates in mission one or only after the manual-loop baseline is
reproduced (the RD-Agent lesson: match the manual loop first, then automate).

## 6. Register and roadmap entries

- Register: `PROTOTYPE/EXPERIMENT`, method only — karpathy/autoresearch row in
  `docs/reference/technology-decision-register.md` (Agent sandbox and research
  frameworks), commit `228791f…`, license MIT-claimed/text-absent, state
  `NOT PRESENT; RESEARCH ONLY`.
- Roadmap: dated note in I7
  (`docs/plans/native-first-integration-roadmap.md`) — method adopted-in-plan
  (adapted), upstream code rejected, I7 status unchanged (OPEN).
- Alpha Team: dated note in `docs/plans/alpha-team-extension.md` (Capability
  and dependency admission) — the loop maps to the Experiment Conductor role
  under existing boundary rules; `NEVER STOP` and host execution explicitly
  rejected.

## Sources

Upstream at `228791fb499afffb54b46200aca536f79142f117`:
`README.md`, `program.md`, `prepare.py`, `train.py`, `pyproject.toml`,
`analysis.ipynb` (clone: `~/advisorai-external/autoresearch`).
AdvisorAI: technology decision register (qualification contract, Optuna/Qlib
rows); `alpha-team-extension.md`; I7 section of
`native-first-integration-roadmap.md`; `simple-baselines-preregistration-2026-12-11.md`
(#276 accounting, consumed 2023+); `paper-code-demonstrator-2026-12-11.md`
(Hermes + bwrap pattern, dev-fold truncation); `src/advisorai/research/registry.py`.
