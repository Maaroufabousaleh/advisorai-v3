# Prompt/routing OSS evaluation (§7) — compiler micro-bench + tool verdicts (2026-12-11)

Offline, $0, no installs, no runtime dependencies added. Part A is measured
by `scripts/prompt_compiler_bench.py` (results:
`docs/plans/prompt-compiler-bench-2026-12-11.results.json`); Part B is a
docs-only evaluation of official upstream repos. Nothing here promotes a
tool into the stack.

## Our stack today (the baseline Part B is judged against)

- **PromptCompiler** (`src/advisorai/gateway/prompt_cache.py`, #307,
  opt-in, default off): deterministic, structure-only. Canonical section
  order (instructions → schema → source_refs → cutoffs →
  negative_evidence → evidence → history → task), within-kind
  exact-duplicate removal, and budget trim of *explicitly tagged,
  droppable* `[evidence priority=N]` blocks only. Protected kinds
  (`instruction`, `schema`, `source_ref`, `cutoff`, `negative_evidence`,
  `task`) and untagged/tool content are never dropped; if protected
  content alone exceeds budget it reports `over_budget=True`. No semantic
  rewriting, no paraphrase, no summary.
- **Token numbers are estimates**: `estimate_tokens` is
  `ceil(chars/4)` (`ESTIMATE_BASIS = "char_div_4_estimate"`), never a
  provider count. Provider usage is recorded post-hoc only.
- **ExactResponseCache**: content-addressed key over the prompt *as
  dispatched* (compiled sha + `COMPILER_VERSION` when on, raw sha when
  off), plus model/provider/schema/sampling/`data_snapshot_id`/
  `as_of_cutoff`/privacy+data class. Restricted classes are never cached.
- **TierRouter** (`src/advisorai/gateway/tier_router.py`, #306 opt-in):
  deterministic L0–L6 classification (minimum capability floor, never
  downgraded), privacy gate (restricted never to public delegates),
  price-attestation gate (L1–L4 only zero-price-verified delegates;
  L5/L6 only paid-capable + budget-approved), quota-aware delegate order.
- **Prompt levels** (adopted-design, `AGENTS.md`): P0 minimal is the
  default for external agents, P1 standard next; raise only with a
  recorded reason. #307 compilation/caching supports P0/P1 but is not
  the default dispatch path.

## Part A — measured compiler bench

Reproduce (repo Python env, offline):

```bash
python scripts/prompt_compiler_bench.py
# council_packet_dedup:  raw_est=1030 compiled_est=825 (19.9%) dedup=10 dropped=0 survival=100.0% kept=15/25
# autoresearch_dedup:    raw_est=2443 compiled_est=1273 (47.9%) dedup=2  dropped=0 survival=100.0% kept=7/9
# budget_trim:           raw_est=476  compiled_est=71  (85.1%) dedup=0  dropped=1 survival=100.0% kept=6/7
# exact_cache: off_hits=1/4 on_hits=2/4 delta=+1
# status=passed
```

| Scenario | Shape | Raw chars | Compiled chars | Raw est. tokens | Compiled est. tokens | Δ est. |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `council_packet_dedup` | Real `frozen_packet` (4 sources) + `default_specs` roles; `specialist_prompt` shape from `run_i2_council.py`; system/schema/cutoff/negative-evidence/source-ref markers; packet evidence + system re-sent per turn (3×), 4 specialist tasks, final task | 4095 | 3300 | 1030 | 825 | −19.9% |
| `autoresearch_dedup` | Campaign-1 interface appendix (`score(series, calendar, idx)`, math-only) + real `candidate_contract_text()`; system re-sent as history over 3 generations; `[cutoff]` dev-bars marker; final write task | 9761 | 5089 | 2443 | 1273 | −47.9% |
| `budget_trim` | TEXT mode, budget=120 est. tokens; `[evidence priority=0]` 1600-char droppable block + `[evidence priority=10]` short block + protected schema/cutoff/negative-evidence/task | 1898 | 281 | 476 | 71 | −85.1% |

Interpretation, honestly scoped:

- Council savings are modest (−19.9% of the *estimate*) because a real
  council request is mostly distinct specialist tasks — only the re-sent
  system history and packet evidence dedup (10 of 25 blocks). The earlier
  synthetic note (`prompt-cache-benchmark-2026-12-11.md`, −71.8%) used a
  filler-repeated shape (`test_council_prompt_benchmark_reduction`); this
  bench supersedes it for packet-shaped traffic. Do not quote the old
  number for council planning.
- Autoresearch savings are large (−47.9%) because the contract appendix
  (~1.2k est. tokens) is re-sent verbatim each generation; one copy
  survives, which is exactly the compiler's job.
- Trim audit: the priority-0 block (1 dropped, sha recorded) is gone,
  priority-10 evidence, schema, cutoff `2026-12-11T00:00:00Z` (exclusive),
  negative-evidence marker, and task all survive. Tiny-budget subcase
  (budget=10): both droppable blocks trim (2 dropped),
  `over_budget=True`, and *every protected required substring still
  survives* — the compiler flags instead of cutting protected content.
- Quality gate (asserted in-script, exit non-zero on any miss): required
  substrings — cutoffs, schema field names, source ids/families, all four
  packet texts verbatim, `score(series, calendar, idx)`, `# family:` /
  `# hypothesis:`, contract forbidden-pattern lines — survive **100%**
  in all scenarios (18/18 council, 19/19 autoresearch, 7/7 trim).
- Exact-cache delta (real `ExactResponseCache`, temp file): with
  compilation on, a request with duplicate blocks inserted before the
  final task hits (+1 vs raw); exact repeats hit under both; near-duplicate
  (1-char task change) and distinct tasks miss under both. **4-case
  corpus: off 1/4, on 2/4, delta +1.** This is a lookup-key delta, not a
  measured provider-billing saving.

Limits found while measuring:

- Dedup is *within-kind and exact*: a 1-character change is a miss, and
  duplicates appended *after* the final user message change last-user
  task classification, so they do not dedup the same way. Reorderings
  within a kind also change the assembled text (canonical order is kind,
  then source position). Cache gains therefore depend on real dispatch
  shape, not on "duplicate-ish" prompts in the abstract.
- All token deltas are `char/4` estimates. They rank shapes correctly
  but must not be reported as provider tokens or cost.

## Part B — OSS evaluation (docs only, nothing installed)

| Tool | Upstream | License | Dep weight | Offline-runnable? | Verdict |
| --- | --- | --- | --- | --- | --- |
| LLMLingua-2 | [microsoft/LLMLingua](https://github.com/microsoft/LLMLingua) | MIT | Heavy: `torch`, `transformers`, `accelerate`, `tiktoken`, `nltk`, `numpy` + a downloaded BERT-level compressor model | Only with a pre-fetched, pinned, hashed model artifact; first run fetches from Hugging Face | **Reject for protected paths; defer otherwise** |
| RouteLLM | [lm-sys/RouteLLM](https://github.com/lm-sys/RouteLLM) | Apache-2.0 | Heavy: `torch`, `pandas`, `scikit-learn`, `transformers`, `datasets`, `litellm`, `openai` (+ `fastapi`/`uvicorn` to serve, `sglang` extra for eval) | Router inference can be local (`mf` is lightweight), but trained routers assume an OpenAI embedding key and a GPT-4/Mixtral pair | **Defer** |
| DSPy | [stanfordnlp/dspy](https://github.com/stanfordnlp/dspy) | MIT | Moderate core (pydantic/pyyaml/regex/orjson/… + `gepa`); provider extras (`litellm`, `openai`, …) are optional — current README states no LiteLLM runtime dependency | Optimizers need live LM calls by design; signature/module tests can run against a deterministic stub LM | **Trial (scoped, offline, non-runtime)** |
| Promptfoo | [promptfoo/promptfoo](https://github.com/promptfoo/promptfoo) | MIT (now part of OpenAI; repo states it remains open-source MIT) | Heavy JS/Node tree, outside our Python `pyproject` | Yes for local/exec providers — evals run locally; only live-provider configs need keys | **Trial (dev-only CLI, no repo/runtime dep)** |

### LLMLingua-2 — lossy compression vs protected-content invariants

Gap it would fill: sub-exact compression. Our compiler only removes
whole duplicated blocks and tagged droppable evidence; LLMLingua-2's
token classifier (distilled from GPT-4 labels, ACL 2024 Findings) can
shrink *non-repeated* prose 3–6× faster than v1 with claimed minimal
loss. That is a real capability we lack.

Why reject/defer: it is lossy by design — it drops tokens it judges
non-essential. On council/autoresearch traffic the tokens it must never
drop are precisely the ones a general compressor has no reason to
privilege: cutoff timestamps, schema field names, citation ids, numbers
(`45%`, `1.5%`), and negative-evidence markers. Our Part A gate
(100% required-substring survival, §12/P2-style quality gates) is a
verbatim-survival contract; a token classifier cannot sign it. Applying
it anywhere near protected kinds would trade a measured exact win for an
unmeasurable semantic risk on the highest-stakes strings in the prompt.

Entry criteria to revisit: (1) applied *only* to droppable
`[evidence priority=N]` blocks, never to instruction/schema/source_ref/
cutoff/negative_evidence/task; (2) model artifact pinned by revision +
sha256, fetched once deliberately, then fully offline; (3) `torch`/
`transformers` admitted only behind an optional extra with a measured
size/startup budget; (4) Part A survival gate extended to evidence
citations/numbers passes at 100% on the bench corpus; (5) a council
evidence run shows no stance/claim degradation vs uncompressed.
Until all five: **reject for protected paths, defer generally.**

### RouteLLM — strong/weak dichotomy vs our L0–L6 router

Gap it would fill: a *learned* router. RouteLLM's `mf`/`sw_ranking`/
`bert` routers predict whether a query needs the strong model, trained
on human-preference pairs for one specific model pair
(GPT-4-1106-preview vs Mixtral-8x7B). Our TierRouter is deterministic
classification with hard gates; a learned router could in principle
catch capability needs our rules miss.

Adaptation cost, honestly: RouteLLM is a **two-model** framework
(`strong_model`/`weak_model`, one cost threshold). Ours is a seven-tier
(L0–L6) multi-provider router with constraints RouteLLM has no concept
of: privacy class (restricted → local/private delegates only),
zero-price attestation, paid-capability + budget approval, per-provider
quota/breaker state, and recorded actual/snapshot model identity. Mapping
L0–L6 onto strong/weak pairs means either one binary router per tier
boundary (each needing its own calibration data we do not have) or a
rewrite of the routing core. Its shipped routers are trained on the
GPT-4/Mixtral pair and Chatbot-Arena preferences — neither transfers to
our free-first Gemma/muse chains or council tasks; `mf` also still
requires an OpenAI key for embeddings. Threshold calibration on Arena
data would actively mislead here. Cost saving claims (up to 85% at 95%
GPT-4 quality on MT-Bench) are benchmark- and pair-specific.

Entry criteria: (1) a labeled preference/quality dataset from *our*
traffic (council + autoresearch outcomes per tier); (2) per-tier-pair
calibration showing the learned router beats deterministic TierRouter
classification on held-out requests; (3) privacy/attestation/quota gates
preserved *outside* the learned score (router proposes, gates dispose);
(4) no OpenAI-key or `torch`-serving requirement on the default path.
Until then: **defer** — do not adopt the runtime; at most, borrow its
evaluation-harness idea (router-vs-router on labeled traffic) later.

### DSPy — prompt optimization vs no-semantic-rewriting

Gap it would fill: ours is the only candidate that addresses prompt
*quality* rather than size or routing. DSPy compiles declarative
signatures/modules and optimizes instructions/demonstrations
(BootstrapFewShot, COPRO, GEPA) against a metric. Our council specialist
prompts and autoresearch generation prompts are hand-written strings; a
scoped offline optimization pass over the specialist signature
(stance/claim/schema fields) is a plausible quality win.

Risk/cost: DSPy's optimizers *rewrite* prompts — the opposite of
PromptCompiler's contract (no semantic rewriting; protected schema/
cutoff text verbatim). An optimizer output must therefore be treated as
untrusted candidate text: frozen, diffed, and admitted only through the
same survival gate + council evidence checks as any hand edit, never
wired into dispatch. Core deps are moderate and provider extras are
optional, but optimizer runs need live LM calls (cost + credentials via
`CredentialResolver` scopes only), so trials must be budgeted and offline-
stubbed first.

Entry criteria: (1) trial scoped to *one* signature (council specialist)
with a deterministic stub LM for harness tests; (2) any live optimization
run is a separately approved, capped experiment; (3) optimized prompt
passes the Part A 100%-survival gate for schema/cutoff/citation strings
and a council evidence comparison before promotion; (4) DSPy stays out
of runtime deps (dev/experiment extra at most). **Trial under those
constraints.**

### Promptfoo — external eval harness, lowest coupling

Gap it would fill: a declarative, CI-friendly eval/red-team CLI over
prompt+model combinations. Our prompt quality checks today are pytest
contracts and one-off bench scripts; Promptfoo's YAML test cases,
assertions, and exec/custom providers could run the *same* deterministic
checks (required-substring survival, schema conformance) as a regression
gate without touching the gateway.

Cost/risk: it is a large Node/TypeScript tree (npm/brew/pip wrappers),
now under OpenAI — governance has changed even though the repo remains
MIT. It must never become a runtime or `pyproject` dependency. Its
strength (live-provider matrices, red-teaming) needs API keys; our use
would be the offline subset: exec providers invoking local fakes/bench
scripts, no keys, results as artifacts.

Entry criteria: (1) pinned version, installed only in a dev environment,
never in the repo env or CI image by default; (2) config restricted to
offline exec/local providers — a config requiring a live key fails the
trial; (3) it must reproduce a Part A assertion (e.g. survival 100%) as a
Promptfoo test case before any wider use; (4) no prompt/evidence leaves
the machine (local-only run attested). **Trial as a dev-only external
tool.**

## Verdicts and next step

- **LLMLingua-2: reject (protected paths) / defer.** Lossy token dropping
  cannot meet the verbatim-survival contract for cutoffs/schemas/
  citations; heavy `torch` stack for a capability our exact compiler
  already covers risk-free on repeated traffic.
- **RouteLLM: defer.** Two-model learned router does not map onto
  L0–L6 + privacy/attestation/quota gates without new labeled traffic
  data we do not yet collect.
- **DSPy: trial, scoped and offline.** Only candidate addressing prompt
  quality; optimizer output admitted only as frozen, gated text.
- **Promptfoo: trial, dev-only.** Lowest coupling; offline exec-provider
  evals could formalize our bench assertions as CI gates.

No installs were performed for this evaluation. Recommended next step is
a single scoped trial decision (DSPy specialist-signature optimization
*or* Promptfoo offline harness — not both at once), each behind the
entry criteria above and the Part A survival gate. The compiler itself
needs no new dependency: its measured wins (−19.9% council, −47.9%
autoresearch estimates; +1 exact-cache hit on the duplicate corpus)
stand on exact dedup alone.
