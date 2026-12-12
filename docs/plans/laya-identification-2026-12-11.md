# Laya identification and Decision Model alternatives — 2026-12-11

Status: **docs-only probe; no download >200 MB, no install, no inference call.**
Repository mining, upstream verification, and a trial recommendation for the
local learned `DecisionModelPort` backend. Nothing here admits a model,
changes authority, or alters the qualified local backend (`ReferenceDecisionAdapter`,
#313). Security and execution boundaries (`RiskKernel`, OMS, `CredentialResolver`)
are untouched.

## Verdict

**ACQUIRABLE — identified with high confidence.** The intended upstream is
almost certainly **Convai Innovations' Laya** (`NandhaKishorM/laya` on GitHub,
`convaiinnovations/laya*` on Hugging Face, PyPI `laya`): a small, local,
non-autoregressive SystemOne decision model answering typed
choice/score/noul questions with calibrated probabilities in a single forward
pass — verbatim the role this repo assigns to "Laya" (§1), introduced into
this repo's docs on 2026-09-30, twelve days after the upstream repository was
created on 2026-09-18 (§3). Code and weights are Apache-2.0 (§2). The repo
never pinned a URL, checkpoint, or version, so this identification is an
inference the owner should confirm before any download (§5, entry criterion 1).

**Recommendation: pursue an isolated Laya encoder trial** (`convaiinnovations/laya-typed-decisions`
first, behind a new SystemOne-wire `DecisionModelPort` adapter in a sidecar
runtime), with Kev-0.8B as the second arm on the same harness, and
`ReferenceDecisionAdapter` retained as default/fallback throughout. Staying
Reference-only is the fallback if the entry criteria in §5 are not met. Jev
and Gemini Decision endpoints remain deferred pending the #309 owner-key
slice; they are not the trial path (§4).

## 1. What this repo claims about Laya (repository mining, 2026-12-11)

Word-boundary `rg -i -w laya` over the worktree (HEAD `5dade9d`). Every
substantive mention:

| # | Location | Exact claim |
|---|---|---|
| 1 | `advisorai-federated-multi-agent-quant-architecture-v3.md:284` | "Laya typed-decision model or equivalent small local non-autoregressive decision model \| local System-One synthesis through `DecisionModelPort` \| initial reference adapter; qualification and admission remain pending" |
| 2 | architecture `:313` (§5.3) | "Initial and challenger adapters are `LayaAdapter`, `KevAdapter`, optional remote `JevAdapter`, and future `AdvisorCDMAdapter`. All implement the same port." |
| 3 | architecture `:591` (§5.4 data pipeline) | "Optional teacher records may include Laya, Kev, selected Jev calls…" in design-only `DecisionTrainingRecord`s |
| 4 | architecture `:912` (scope table) | "Local Decision Model \| Laya typed-decision reference through `DecisionModelPort`; exact adapter admission remains separate" |
| 5 | `advisorai-v3-alpha-team-plan.md:146` | "Optional Laya/Kev/Jev/frontier-model teachers" |
| 6 | `docs/decisions/0008:16` | Roster row: "Local typed System-One decision \| Laya typed-decision adapter or equivalent small local decision-specialized model behind `DecisionModelPort`" |
| 7 | `docs/decisions/0009:33` | "`LayaAdapter` is the initial local reference…" (ADR status line: "contract and adapters are planned, not implemented or admitted") |
| 8 | `docs/plans/README.md:74` | "a local typed Decision Model reference (Laya or equivalent)"; one global GPU lease |
| 9 | `docs/plans/alpha-team-extension.md:120` | "Optional Laya/Kev/Jev/frontier-model teachers and human annotations have separate provenance" |
| 10 | `docs/plans/phase-00:22` | Integrate "the Laya or equivalent local Decision Model adapter… Integration status is not comparative admission" |
| 11 | `docs/plans/phase-05:24,35` | "Provide reference `LayaAdapter` (or equivalent…)"; "Laya and Kev remain local/shadow prototypes until their exact artifacts pass" |
| 12 | `docs/reference/technology-decision-register.md:152` | Laya: "**PROTOTYPE/EXPERIMENT** behind DecisionModelPort, local and shadow-only… Pin exact upstream/checkpoint and license; measure within the 8 GB VRAM/16 GB RAM envelope; validate schema, timeout, abstention, malformed output, calibration, privacy, fallback, replay, and zero authority." State: "Existing planning reference only; no admission implied. Phase 5." Kev row (:153) applies the same checks. |
| 13 | `docs/plans/decision-hybrid-benchmark-2026-12-11.md:11-20` (#313) | "Laya" appears only in planning documents; "no `LayaAdapter` class, checkpoint, registry entry, or model artifact anywhere in `src/`"; only qualified local backend is `ReferenceDecisionAdapter` |
| 14 | `docs/runbooks/model-runtime-qualification.md:348,365` (#313 addendum) | `ReferenceDecisionAdapter` = "only qualified local `DecisionModelPort` backend today… This, not 'Laya', is what runs locally"; Laya = "placeholder… **NOT IMPLEMENTED.** Do not cite Laya as a running model" |
| 15 | `src/advisorai/decision/remote.py:3-5`, `scripts/run_decision_benchmark.py:4-5` | Code comments repeat #13: `LayaAdapter` named in ADR 0009; no qualified local neural backend exists |

Intended contract, consolidated from ADR 0009 / architecture §5.3 / phase-05:

- **Role:** local System-One synthesis of a calibrated evidence bundle into a
  typed proposal; the deterministic Portfolio Constructor, then `RiskKernel`,
  retain all authority. No order/risk/self-promotion powers; failure, late,
  invalid, or quarantined output ⇒ missing evidence, permitted fallback, or
  ABSTAIN.
- **Protocol:** `propose(DecisionModelInput) -> DecisionProposal`
  (`src/advisorai/decision/__init__.py:101-107`): LONG/SHORT/FLAT/ABSTAIN,
  probabilities summing to 1, `calibrated_confidence ∈ [0,1]` (0 iff
  ABSTAIN), score, horizon, optional regime, uncertainty, evidence ids
  (required unless abstaining), missing-evidence/disagreement, expiry;
  prose optional. `DecisionModelArtifact` pins model/adapter/code/config/
  snapshot/evidence identity for replay.
- **Hardware envelope:** RTX 4060 8 GB VRAM / 16 GB RAM workstation
  (register :55, :152); lazy load under the single global GPU lease;
  Phase 5 requires measuring RAM/VRAM and latency on target hardware.
- **Admission bar (register :152):** exact upstream/checkpoint/license pin;
  schema, timeout, abstention, malformed-output, calibration, privacy,
  fallback, replay, zero-authority validation. Shadow-only until then.
- **Not claimed anywhere in-repo:** an upstream URL, checkpoint name/revision,
  parameter count, license, latency figure, or benchmark for Laya. The name
  arrived without provenance (§3 dating) and has been a placeholder ever since.

## 2. Upstream verification (all checks 2026-12-11; metadata only, no weights downloaded)

### 2.1 Identity — the match is exact on every repo descriptor

GitHub `NandhaKishorM/laya` (queried via `gh api` 2026-12-11):

- Description: "Non-autoregressive System 1 decision engine. Typed choice,
  score and yes/no decisions over any text in a single forward pass, in 100+
  languages, with a router that picks the right checkpoint per request."
- Created 2026-09-18; pushed 2026-12-09; latest release `v0.6.0` (2026-12-09,
  commit `a3f64e7`); Apache-2.0 (`LICENSE`, SPDX `Apache-2.0`).
- PyPI `laya` 0.6.0, Apache-2.0, `requires-python >=3.10`; classifiers include
  "Development Status :: 4 - Beta".
- Paper cited in README: M & M, "From Laya to Vega: Open Non-Autoregressive
  Decision Models with Calibrated Probabilities", *Preprints* 2026,
  2026110781, DOI `10.20944/preprints202611.0781.v1` (Crossref metadata
  verified 2026-12-11: published 2026-11-09; publisher page returned HTTP 403
  to this probe — not treated as evidence beyond existence).

Sibling-name corroboration: the repo's other two named decision models are
also real SystemOne-family projects with the same wire protocol — **Kev**
(`jaredpalmer/kev`, created 2026-09-17, Apache-2.0; "Jev-like family…
built on top of Qwen3.5/3.8", 0.8B/4B/9B/27B, TypeSafe SystemOne API) and
**Jev** (TypeSafe hosted; §4). Three invented placeholder names would not
coincide with three real projects in one protocol family; Laya/Kev/Jev in
this repo denote that family.

### 2.2 Checkpoints (Hugging Face API, `?blobs=true`, 2026-12-11)

| Repo | Revision (HF `sha`) | Params | Weights file | Size | License (card) |
|---|---|---|---|---|---|
| `convaiinnovations/laya-typed-decisions` | `4d97aac55f30519d9a992818523e81cd33eedc94` | 421,293,830 (F16) | `model.safetensors` | 842.6 MB | apache-2.0 |
| `convaiinnovations/laya` (router bundle; English subfolder) | `ed6524f5ce8961e6b8dbd25004fa9b8ac8e80ec5` | 421,293,827 (F16) | `model.safetensors` | 842.6 MB | apache-2.0 |
| `convaiinnovations/laya-multilingual` | `d271d5625fc09acfb6e28398584275fdbec9134f` | 321,908,998 (F16) | `model.safetensors` | 643.8 MB | apache-2.0 |

- The `convaiinnovations/laya` bundle totals 2,372.6 MB across all
  subfolders — **pin and fetch exactly one checkpoint**, never the bundle, in
  any trial slice. All three repos `lastModified` 2026-12-02 (API).
- All use custom `model_type: "laya"`, architecture `LayaTypedDecisions`
  (ModernBERT/mmBERT encoder + typed heads) — **not** loadable by a stock
  `transformers` pipeline; upstream `laya` code must execute to serve them.
- Ollama also lists `laya:421m-typed-decisions-bf16` (846 MB, 8K context) and
  llama.cpp decision-model support exists via `/v1/systemone`, but the
  llama.cpp Laya PR (#29363) was **closed unmerged** as queried 2026-12-11 —
  treat GGUF/Ollama paths as unqualified alternatives, not the trial default.

### 2.3 Runtime and protocol — typed SystemOne, not chat

- Python: `laya.Agent().predict(state, questions)` where each question is
  `{type: choice|score|noul, instructions, criteria?}`; answers carry
  `choice`/`probabilities`/`answer_confidence` (encoders) or, on the newer
  Vega lane, `prediction_set` (conformal), `abstain`, `route ∈ {auto, review}`.
  One forward pass; no text generation.
- HTTP: `laya-serve` exposes `POST /v1/systemone` (+ `/batch`, `/route`,
  `GET /health` reporting loaded checkpoint revisions/device) explicitly
  wire-compatible with TypeSafe's Jev `/v1/systemone` (`LAYA_JEV_STRICT=1`
  removes non-Jev fields); optional bearer key (`LAYA_API_KEY`), loopback
  binding configurable, idle-unload supported. This is the same request
  shape the #309 probe recorded for hosted Jev (`{model, state, questions}`),
  which makes one SystemOne client adapter serve Laya, Kev, Jev, and Gemini
  Decision backends interchangeably (§4).
- Upstream performance claims (vendor-reported, T4): p50 32.8 ms for one
  question; English encoder 39.5 ms on a T4, ~0.14 s/call on an Apple M5 CPU
  (README "What's new in 0.6.0"). No RTX 4060 measurement exists — the trial
  must measure it (§5).
- Upstream benchmarks are generic-text suites (AG News, banking77,
  typed-decisions 0.766 for the fine-tuned checkpoint vs 0.362 base), and
  `BENCHMARKS.md` itself flags that Jev figures are "third-party published,
  never measured here" and that the 0.766 cell has no committed result file.
  **No finance/evidence-packet accuracy is claimed or implied.** The trial's
  labelled-packet bake-off (§5) is the evidence that matters here.

### 2.4 The blocker: dependency isolation (install-time, not import-time)

`pip install laya` **cannot** enter AdvisorAI's main environment:

- `laya` 0.6.0 declares core deps `torch>=2.0.0`, `transformers>=4.48.0`,
  `safetensors`, `huggingface_hub`, `numpy`, **`vegaml>=0.20.8`**,
  `cryptography>=41` — vegaml is a hard dependency even though the encoder
  path never imports it.
- `vegaml` 0.20.8 (PyPI, queried 2026-12-11) requires **`transformers>=5.17`**,
  `torch>=2.4`, `huggingface_hub>=0.30,<3.0`.
- AdvisorAI pins `transformers>=5.5,<5.6` (`pyproject.toml` `[models]` extra) —
  the resolver cannot satisfy both. Forcing it would silently upgrade the
  shared stack every other local runtime uses.

Consequence: Laya must run **sidecar-isolated** — its own venv/container
process (the existing `model_runtimes/<name>/requirements.in` pattern),
loopback-only, serving `/v1/systemone`; the main process only speaks HTTP.
That isolation also contains the other supply-chain surface: a Beta-classified
package releasing weekly (0.5.10→0.6.0 within 2026-11-30…12-09), a second
same-author package (`vegaml`) in the tree, optional extras (MCP, TileLang,
vision/audio) that a trial must not install, and signed-policy/fitted-head
features (Ed25519 policy verification via `cryptography`) that should stay
out of scope entirely. Pin wheel hashes + checkpoint revision + file SHA-256
at trial time; no auto-update.

### 2.5 Same-name disambiguation

Dated searches (§6) for `"Laya" typed decision model`, `site:huggingface.co
Laya`, and GitHub `LayaAdapter|DecisionModel` converge uniquely on the Convai
project above; the HF author search returns exactly the three `laya*` repos
in §2.2. The scoped claim is: **no other typed-decision/SystemOne model named
Laya was found on 2026-12-11**; unrelated same-name projects (music, language,
products) exist in the wider web but match none of this repo's descriptors
(System-One, typed, non-autoregressive, Kev/Jev siblings, `DecisionModelPort`).

## 3. Dating — why this identification, and why now

| Date | Event | Source |
|---|---|---|
| 2026-09-17 / 09-18 | Upstream `jaredpalmer/kev` and `NandhaKishorM/laya` created | `gh api` 2026-12-11 |
| 2026-09-30 | Laya/Kev/Jev/AdviserCDM naming enters this repo wholesale: commit `0a43ee9` "docs: rebase roadmap on session-oriented workstation" adds architecture §5.2/§5.3 lines, ADR 0008, ADR 0009, phase-00/05 items, plans README roster (`git show 0a43ee9`) | this repo |
| 2026-11-11 | Technology decision register adds the Laya row: PROTOTYPE/EXPERIMENT, "pin exact upstream/checkpoint and license" (`2ebbb70`) | this repo |
| 2026-11-09 | Laya→Vega preprint published | Crossref, §2.1 |
| 2026-12-02 | All three HF Laya checkpoints last modified | HF API, §2.2 |
| 2026-12-09 | `laya` v0.6.0 released (English encoder is default again; Vega lane opt-in via `vegaml=True`) | GitHub releases API |
| 2026-12-11 | #313 records Laya as placeholder-only; this probe identifies the upstream | this repo |

The 12-day gap between upstream creation and in-repo naming, plus the exact
descriptor/sibling match, is the identification evidence. It is strong
inference, not proof — hence owner confirmation as entry criterion 1.

## 4. Alternatives matrix

Criteria per the assignment: typed-protocol fit to
`propose() -> DecisionProposal` (mapping cost), license, size vs RTX 4060
8 GB, offline/private capability. "Mapping cost" is judged against the
fail-closed contract `RemoteDecisionAdapter` already implements (#313):
adapter stamps all identity/expiry, validates probabilities sum to 1,
abstain ⇒ zero confidence, any failure ⇒ typed ABSTAIN.

| Candidate | Protocol fit / mapping cost | License | Size on 8 GB RTX 4060 | Offline / private | Evidence state today | Trial verdict |
|---|---|---|---|---|---|---|
| **Laya encoder** (`laya-typed-decisions`, 421M) | **Low.** Native SystemOne `choice{long,short,flat}` → stance + probabilities directly; `abstain` flag → ABSTAIN/0-conf; one `score` question optional for `score`. Sidecar `/v1/systemone` client reuses the Jev wire shape. | Apache-2.0 code + weights | 843 MB FP16 weights; one checkpoint resident fits easily (measure) | Yes — loopback sidecar, no egress | Upstream generic-text benchmarks only; zero finance evidence; dep conflict forces isolation (§2.4) | **Trial arm 1 (§5)** |
| **Laya Vega lane** (0.8B reader + engine) | Low (same API + `prediction_set`/`route`), but 73K context/media unused by evidence packets | Apache-2.0 (`vegaml` too) | 0.8B reader + engine fits; heavier than encoder | Yes | Vendor: encoder beats Vega zero-shot on short English (68.4% vs 55.8%, 513 answers) and is 5–10× faster on CPU (README 0.6.0 notes) | Defer; only if encoder context/calibration fails |
| **Kev-0.8B** (`jaredpalmer/kev-0.8b` @ `bf75a6a…`) | **Low.** Same TypeSafe `/v1/systemone` (SDK drop-in); same choice-mapping as Laya, so one adapter, two backends | Apache-2.0 (adapter + Qwen3.5-0.8B-Base) | Adapter 43 MB + base ≈1.6 GB bf16 — fits | Yes (local server) | Vendor held-out "new sources" accuracy 0.648/0.697 (dev/test); not on PyPI (name collision — install from source via `uv`, Python 3.12/3.13) | **Trial arm 2** — same harness, head-to-head vs Laya |
| **Kev-4B / 9B / 27B** | Low (same wire) | Apache-2.0 | 4B bf16 ≈8 GB weights alone; 9B/27B exceed — **does not fit** the envelope with anything else resident | Yes | Higher vendor scores, irrelevant if it cannot co-reside under the GPU lease | Excluded for this workstation |
| **Jev via OpenCode SystemOne** (#309) | **Low** — native `{model,state,questions{noul\|choice\|score}}`; answers per question id | Hosted terms **unverified** (register: REQUIRES-MORE-INFORMATION; priority bump only) | n/a (remote) | **No** — state leaves the machine | #309 (2026-12-11): `jev-1.14`/`jev-1.13` $0.042/1M input, output free; `jev-1.13-free` listed free but keyed non-native callability **unproven**; no `OPENCODE_API_KEY` in env or `CredentialResolver` registry (fail-closed); retention/training/region/commercial terms unknown | Deferred — revisit only after the §8 owner-key slice in `opencode-ecosystem-probe-2026-12-11.md` proves callability + `billing_source` accounting |
| **Gemini Decision 1** (OpenCode SystemOne or Google Decisions API) | **Low** — same SystemOne shape, calibrated probs, zero output tokens; media parts in `state` | Hosted terms unverified in-repo (Google 55-day retention exception noted in #309 for Console defaults) | n/a (remote) | **No** | #309: $0.10/1M input via OpenCode (`gemini-decision-1`); eligibility unknowns identical to Jev — OpenCode key absent (#309), Google key verified absent (#305, register) | Deferred — same owner-key slice as Jev; cheapest *paid* remote arm if ever authorised ($0.10/1M in, output free) |
| **`ReferenceDecisionAdapter`** (incumbent, #313) | Native — it *is* the port; gate-fail→ABSTAIN, gate-pass→FLAT | n/a (in-repo) | 0 (deterministic) | Yes | Qualified per #313; remote TEXT adapters schema-failed the conflicting-evidence packet, reference never does | **Keep as default + fallback + bake-off baseline in all arms** |
| **Remote TEXT chat → strict JSON** (#313 `RemoteDecisionAdapter`; incl. any local small chat LLM) | **High** — prose model must be coerced to schema: measured 1/3 and 2/3 schema-valid, both failed the hard packet, 0.5–16 s latency | Varies (free routes $0-verified per call) | Local 0.6–4B chat fits | Remote: no; local chat: yes | #313 n=4: advisory-only second opinion; a local chat LLM inherits the same parsing/calibration cost with weaker guarantees than SystemOne-native models | Not a trial candidate; a local chat backend is dominated by Laya/Kev on protocol fit |
| **LightGBM classifier → `AdvisorCDM`** (future learned backend) | **Lowest conceptually** — multiclass probabilities map directly; calibration via held-out fitting | LightGBM BSD-3; already the qualified structured baseline | MBs, CPU | Yes | **Blocked on data**: `DecisionTrainingRecord` pipeline is design-only (architecture §5.4); labels attach after horizons close; P06 forward data begins ≥2026-12-04 | Long-term intended learned model. Laya/Kev fitted-head capability (fit on own labels) is the bridge, not a substitute |

Reading of the matrix: protocol fit is now cheap for every SystemOne-native
candidate because Laya, Kev, Jev, and Gemini Decision share one wire shape.
The discriminators are therefore **licence certainty, offline operation, and
fit** — exactly where Laya/Kev (Apache-2.0, local, sub-GB-to-~2 GB) beat the
hosted endpoints (unverified terms, egress, key-blocked), and where the
incumbent deterministic reference remains the safety floor.

## 5. Recommendation

**Pursue Laya trial (encoder-only, sidecar-isolated), Kev-0.8B as arm 2 on
the same harness; stay ReferenceDecision-only if any entry criterion fails.**
Jev/Gemini Decision stay deferred behind the #309 owner slice. No criterion
below is waivable by this probe; each is recorded so the trial slice can be
authorised (or refused) item by item.

Entry criteria (all required before any download):

1. **Owner confirms identification:** Convai `laya-typed-decisions` is the
   intended "Laya" (or names the intended checkpoint among §2.2). Without
   confirmation, stay Reference-only — do not download on inference alone.
2. **Exact pin recorded:** `laya` v0.6.0 (tag/commit `a3f64e7…`, wheel
   hashes), checkpoint `convaiinnovations/laya-typed-decisions`
   @ `4d97aac55f30519d9a992818523e81cd33eedc94`; safetensors SHA-256 taken at
   fetch time in the trial slice (843 MB download authorised there, not here).
   Single checkpoint only — never the 2.37 GB router bundle, never Vega lane.
3. **Isolation reviewed:** sidecar venv/container under a new
   `model_runtimes/laya-encoder/`-style runtime (mirroring existing runtimes),
   loopback bind, `LAYA_API_KEY` set, audit shows **no egress**, main-env
   `transformers>=5.5,<5.6` pin untouched, extras (mcp/vision/audio/fast)
   not installed. GPU use through the existing lease/lazy-load discipline;
   idle-unload on.
4. **Adapter contract:** new `SystemOneDecisionAdapter` implementing
   `DecisionModelPort` over `POST /v1/systemone`, mirroring
   `RemoteDecisionAdapter` fail-closed rules: evidence-gate short-circuit
   (no dispatch on gate-fail ⇒ ABSTAIN), deterministic serialization of the
   evidence bundle into `state` (the port's input carries consensus/ids/
   flags, not numerics — this serialization is the main design work and must
   be versioned + replayable), adapter-stamped identity/expiry/evidence ids,
   probabilities normalised **by validation, not coercion** (sum≠1, unknown
   choice, or `abstain` with confidence ≠ 0 ⇒ ABSTAIN), timeout/transport
   failure ⇒ ABSTAIN. `DecisionModelArtifact` records upstream repo +
   revision + package version.
5. **Shadow-only:** adapter registered as non-default; production wiring
   still constructs `ReferenceDecisionAdapter`. Register Laya row updated
   from "planning reference only" to trial evidence only after measurement.
6. **Preregistered bake-off:** reuse `scripts/run_decision_benchmark.py`
   packets expanded with labelled synthetic evidence packets; arms =
   Reference (baseline), Laya-typed-decisions, Kev-0.8B, (optionally the
   #313 remote rows as advisory reference). Metrics: schema-valid rate
   (invalid ⇒ counted ABSTAIN), stance agreement, probability calibration
   (ECE/Brier) on labelled packets, p50/p95 latency, load time, peak
   RSS/VRAM on the RTX 4060 target, failure modes. Suggested acceptance
   bars for the trial (owner may tighten): invalid-output ⇒ ABSTAIN 100%
   enforced by adapter; p50 < 1 s local; peak VRAM < 4 GB single-checkpoint;
   calibration at least as good as the FLAT baseline's trivial distribution
   on labelled packets **and** directional accuracy above FLAT on packets
   where evidence supports direction; zero network egress observed.
7. **Exit criteria:** if Laya (and Kev-0.8B) fail the bars, record the
   negative result in the register/runbook, remove the sidecar, and remain
   Reference-only until the `AdvisorCDM` data pipeline (forward data from
   2026-12-04, P06) makes a locally-trained classifier the learned arm.

Explicitly out of scope for the trial: Vega lane, fitted heads/policy
verification, multilingual checkpoint, GGUF/Ollama paths, any Jev/Gemini
call, any change to `RiskKernel`/Portfolio Constructor authority, any
promotion beyond shadow.

## 6. Evidence trail (dated 2026-12-11)

Repository mining: `rg -i -w laya` (worktree HEAD `5dade9d`), plus
`git log -S Laya` / `git show 0a43ee9` dating (§3). Primary in-repo sources:
architecture §5.2/§5.3/§5.4, ADR 0008/0009, phase-00/05 plans, technology
decision register, `decision-hybrid-benchmark-2026-12-11.md` (#313),
`opencode-ecosystem-probe-2026-12-11.md` (#309), model-runtime qualification
runbook, `src/advisorai/decision/{__init__,remote}.py`.

Web searches run 2026-12-11 (all converging on §2.1):

- `"Laya" typed decision model AI GitHub Hugging Face`
- `"Laya" non-autoregressive decision model small language model`
- `site:huggingface.co Laya model decision`
- `site:github.com LayaAdapter OR "Laya" "DecisionModel"`
- `"Laya" AI model unrelated projects…` (same-name check, §2.5)
- `"Kev" 0.8B decision model SystemOne Jev alternative`
- `Gemini Decision 1 OpenCode SystemOne endpoint eligibility pricing`

Primary-source verifications 2026-12-11 (no weights >200 MB fetched; largest
artefacts retrieved were README/config/docs pages, each <1 MB; no package
installed; no inference called; no credential read or used):

- `gh api repos/NandhaKishorM/laya` (+ `/license`, `/commits`, `/tags`,
  `/releases`, README raw), `gh api repos/NandhaKishorM/vegaml`,
  `gh api repos/jaredpalmer/kev` (+ README raw),
  `gh pr view 29363 --repo ggml-org/llama.cpp` (closed, unmerged).
- HF API `?blobs=true` for `convaiinnovations/laya{,-typed-decisions,-multilingual}`,
  `jaredpalmer/kev-{0.8b,4b}`; `config.json` (redirect-followed, text only).
- PyPI JSON for `laya` (0.6.0) and `vegaml/0.20.8` (dependency pins, §2.4).
- `docs/http-api.md` raw from upstream `main` (`/v1/systemone` contract, env
  table); Crossref record for DOI `10.20944/preprints202611.0781.v1`.
- models.dev `providers/opencode/models/gemini-decision-1.toml` (accessed
  date inside file: 2026-11-12) for Gemini Decision pricing/endpoint,
  consistent with #309's 2026-12-11 docs fetch.

Mutable figures (star counts, release cadence, catalogue prices) are quoted
as observed on 2026-12-11 and must be re-fetched at trial authorisation.
