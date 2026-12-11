# Local embedding evidence — zero-cost provider probe (2026-12-11)

Status: **probe complete; provider merged behind the existing `Embedder`
port. Retrieval only — embeddings never become an authority source
(ADR 0010), and FTS5-first retrieval remains the default.**

Question: can Research Brain / RD-Agent embedding run locally at zero API
cost on CPU, and which cached model is honest for the job?

## Verdict

- **Default: `BAAI/bge-small-en-v1.5`** (MIT) with its trained CLS pooling —
  fastest, smallest, and the only option whose top-1 retrieval was sensible
  on all six sanity queries.
- **`tabularisai/ModernFinBERT`** (Apache-2.0), mean pooling — usable
  finance-flavoured alternative, ~4.4x slower per text than BGE.
- **`9mark9/finbert-minilm-sentiment`, mean pooling — REJECTED for
  retrieval.** It is a classification fine-tune, not an embedding model:
  mean-pooled vectors are degenerate (cosines ≈0.999 for almost every
  pair, top1–top2 margins ≤0.0032). Its cached snapshot also carries no
  README/license file, so no license claim is made for it here.

## Probe measurements (CPU, batch 32, short texts ≤128 tokens)

Environment: i7-13650HX, torch 2.15.0+cpu, transformers 5.5.4,
huggingface_hub 1.33.0, 10 torch threads, weights loaded
`local_files_only` from the shared HF cache (`~/.cache/huggingface`).
100 short texts repeated from 5 finance sentences; latency = wall time
for the encoded batch after a 5-text warmup. All models: finite values,
norm exactly 1.0 after normalization, repeat-encode cosine 1.0.

| Model | License (snapshot) | `model.safetensors` bytes | sha256 (file) | Revision | Pooling | Dim | Load | 100 texts batch | ms/text | Single text |
|---|---|---|---|---|---|---|---|---|---|---|
| `BAAI/bge-small-en-v1.5` | MIT | 133,466,304 | `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad` | `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` | CLS (its `1_Pooling` config) | 384 | 0.30 s | 0.322 s | 3.22 | 10.64 ms |
| `BAAI/bge-small-en-v1.5` | MIT | (same file) | (same) | (same) | mean (comparison) | 384 | 0.13 s | 0.363 s | 3.63 | 11.70 ms |
| `tabularisai/ModernFinBERT` | Apache-2.0 | 598,442,860 | `498df8a37d2c2e6c8bb74561b7c670d8bdf37e7595c169b939d1a6825fa78dec` | `6c6de8332ea7f6824c0f8917358dce1e669c1710` | mean | 768 | 0.31 s | 1.404 s | 14.04 | 30.93 ms |
| `9mark9/finbert-minilm-sentiment` | not stated in snapshot | 133,467,916 | `6472624b108950532b978d2c4b6dab200cbeba6f54736c1e22a4b82d1e36857e` | `fdbfec0cd09610bd5af26da8998507fe7838e838` | mean | 384 | 0.54 s | 0.590 s | 5.90 | 13.26 ms |

BGE was downloaded **once** into the shared cache
(`huggingface_hub.snapshot_download`, 17 s); no weights are committed to
this repo. Fresh-machine fetch:
`huggingface-cli download BAAI/bge-small-en-v1.5` (then everything below
runs fully offline).

## Retrieval sanity (30-doc in-repo corpus)

Corpus: roadmap `##`/`###` headings from
`docs/plans/native-first-integration-roadmap.md` plus the 10
`NR-2026-…` titles from `docs/plans/negative-results-log.md` (30 unique
titles). Six queries; top-3 with cosine and top1−top2 margin:

**BGE-small CLS — 6/6 sensible top-1.** Margins 0.047–0.235.

| Query | Top-1 (cos) | Margin |
|---|---|---|
| RD-Agent discovery loop blocked on credentials | RD-Agent spike evidence — DEFER (0.8565) | 0.107 |
| Qlib strategy rejected after audit | Qlib spike audit — PASS/REJECTED (0.8806) | 0.113 |
| NautilusTrader paper trading engine | I8 Multi-asset paper trading (0.8185), I1 NautilusTrader 2nd (0.7717) | 0.047 |
| textbook signal fails the gate no candidate passes | NR-…-10 Simple baselines (0.7799) | 0.062 |
| TimesFM forecast worse than naive baseline | NR-…-09 TimesFM worse than naive (0.7721) | 0.075 |
| Hermes Research Brain research factory | I6 Hermes and Research Brain (0.8736) | 0.235 |

(The NautilusTrader query contains "paper trading", so I8 winning over
I1 is the query's fault, not the model's.)

**ModernFinBERT mean — 5/6 sensible top-1**, smaller margins
(0.005–0.124): RD-Agent ✓ (0.8599), Hermes ✓ (0.8997), TimesFM ✓
(0.8227), textbook ✓ (NR-…-05, 0.7923), NautilusTrader top-2 is I1
(top-1 I8, same query effect), but the Qlib query's top-1 is the TimesFM
NR-…-09 title (0.8304) with Qlib titles only 3rd+ — "rejected" dominates.

**FinBERT-MiniLM mean — degenerate.** Almost every document scores
≈0.998–0.999 against every query (margins 0.0001–0.0032); for the
TimesFM query the *best* score is negative (−0.4791). Classic
classification-head anisotropy: unusable for ranking. This is precisely
why a sentiment checkpoint must not be assumed to embed.

## Integration (this PR)

- `src/advisorai/memory/embeddings.py`: new `Embedder` Protocol —
  the existing implicit port (`dimension`, `version`, `embed`,
  `similarity`) made explicit. `HashingEmbedder` already satisfies it.
- `src/advisorai/memory/store.py`: `semantic_search(embedder=...)`
  widened from `HashingEmbedder` to `Embedder` (default unchanged:
  `HashingEmbedder`).
- `src/advisorai/research/local_embeddings.py`:
  `LocalEmbeddingProvider` — lazy `transformers`/`AutoModel` load on CPU,
  `pooling="auto"` reads the snapshot's `1_Pooling/config.json`
  (CLS for BGE, mean otherwise), explicit `pooling=` overrides.
  **Fail-closed, always offline:** missing cache weights →
  `ModelUnavailableError` at construction; missing
  transformers/torch → `ModelUnavailableError` at `load()`. No silent
  download, no fallback embedder, no new framework
  (sentence-transformers is *not* used or required).
- Tests: `tests/research/test_local_embeddings.py` — port conformance,
  missing-weights and missing-runtime fail-closed paths, and a
  skip-guarded (weights absent → skip) determinism test: dim 384, finite,
  unit norm, repeat cosine ≈1.0 within 1e-5.

Note: the two pre-existing FinBERT-family caches have no `refs/main`
entry, so a bare repo-id load with `local_files_only` misses them; the
provider falls back to scanning `snapshots/` in the shared cache
(still offline, still fail-closed).

## RD-Agent embedding path (precise, rdagent 1.0.0 wheel evidence)

Source: `rdagent==1.0.0` wheel inspected directly (the
`/tmp/rdagent-spike-venv` from the earlier spike is no longer present;
the wheel's `rdagent/oai/` code is the same code the spike ran).

- Defaults (`rdagent/oai/llm_conf.py:15-16`):
  `chat_model="gpt-4-turbo"`, `embedding_model="text-embedding-3-small"`.
- The active backend (`rdagent/oai/backend/litellm.py:71-88`,
  `LiteLLMAPIBackend._create_embedding_inner_function`) calls
  `litellm.embedding(model=LITELLM_SETTINGS.embedding_model, input=[...])`
  — **no `api_base`, no `api_key` arguments**. Routing can therefore only
  come from the model string and LiteLLM's own env handling.
- `LiteLLMSettings` (`litellm.py:35-38`) sets `env_prefix = "LITELLM_"`,
  so `LITELLM_EMBEDDING_MODEL=...` overrides the default (parent-class
  env sources also expose the unprefixed `EMBEDDING_MODEL`, which is the
  name `rdagent/app/utils/health_check.py` reads).

Verified against litellm 1.113.2 `get_llm_provider` /
`huggingface/embedding/handler.py` and an end-to-end local probe:

| Option | Setting | Local? | Evidence |
|---|---|---|---|
| **A. Local OpenAI-compatible server (recommended)** | `LITELLM_EMBEDDING_MODEL=openai/bge-small-en-v1.5`, `OPENAI_API_BASE=http://127.0.0.1:<port>/v1`, `OPENAI_API_KEY=<any-local-dummy>`; RD-Agent's exact call shape then POSTs `/v1/embeddings` to a server wrapping `LocalEmbeddingProvider` | Yes, $0 | Probe: stdlib HTTP server over this PR's provider + `litellm.embedding(model="openai/bge-small-en-v1.5", input=[...])` (no api_base/key args, env only) → 384-dim finite vectors. LiteLLM resolves `openai/...` and falls back to `OPENAI_API_BASE` env (`litellm/main.py`). A dummy key is required because LiteLLM rejects a missing key before dispatch; the local server ignores it. |
| B. LiteLLM proxy in front of A | `litellm --config` proxy with a `model_list` entry routing `openai/<name>` to the local server; point `OPENAI_API_BASE` at the proxy (`:4000/v1`) | Yes | Extra hop; only worth it if the same proxy also fronts chat. `rdagent/app/utils/health_check.py` already anticipates `LITELLM_PROXY_API_BASE`/`LITELLM_PROXY_API_KEY` for chat. |
| C. `huggingface/BAAI/bge-small-en-v1.5` | `LITELLM_EMBEDDING_MODEL=huggingface/BAAI/bge-small-en-v1.5` | **No** | LiteLLM's HF embedding handler defaults `api_base` to `https://huggingface.co` (`llms/huggingface/embedding/handler.py:26,357`) — a remote inference call needing network/token. Rejected as "local". |
| D. `ollama/<model>` | `LITELLM_EMBEDDING_MODEL=ollama/bge-small-en-v1.5` | Yes, if Ollama serves it | LiteLLM defaults the base to `http://localhost:11434` (verified). But pooling/weights are then Ollama's build, not the pinned snapshot above. |
| — bare `BAAI/bge-small-en-v1.5` | — | — | Fails: `BadRequestError: LLM Provider NOT provided` (verified). A provider prefix is mandatory. |

Scope honesty: option A removes the *embedding* credential only.
RD-Agent's loop still needs a credentialed **chat** route
(`gpt-4-turbo` default) for hypothesis generation and CoSTEER coding —
the DEFER verdict and its bounded-trial conditions in
`docs/plans/rdagent-spike-verdict-2026-12-10.md` §4 are unchanged by
this PR. No server is shipped here; the probe server above was
throwaway evidence for option A's shape, and productionizing it is
part of that bounded trial, not this PR.
