# ModernFinBERT provenance/license audit — I4-MFB-PROV (2026-12-29)

Upstream-facts-only memo for the I4 model-fabric roster item `I4-MFB-PROV`
(gaps inventory: "training-data provenance/license audit (explicitly
outstanding) and re-evaluation on real labeled headlines (only synthetic tie
measured)"). No model run, no weight download, and no promotion claim in this
slice.

**Recommendation: DEFER qualification.** Keep ModernFinBERT as a
challenger-only, not-qualified candidate on the already-pinned revision; do
not promote it to the primary sentiment role and do not bundle or redistribute
its weights. The checkpoint-level Apache-2.0 label and the base-model chain
check out, but the upstream record does not disclose a training-data chain
that can be cleared (below), and the only local measurement is a synthetic
tie at 4.5× the baseline's weight size. Revisit only if upstream discloses
dataset-level provenance or a real-labeled-headline evaluation shows a gain
over `finbert-minilm` large enough to justify a legal review.

## Method and sources

- Local HF cache first: `~/.cache/huggingface/hub/models--tabularisai--ModernFinBERT`
  is **present**, snapshot `6c6de8332ea7f6824c0f8917358dce1e669c1710`
  (downloaded 2026-12-10), with `config.json`, `README.md` (the model card),
  tokenizer files, and `model.safetensors`. No `refs/main` file in this cache
  layout; the snapshot directory name is the revision.
- Exactly 4 public HF metadata GETs (recorded; nothing downloaded >10 MB, no
  weights fetched):

  | # | URL | Result |
  |---|---|---|
  | 1 | `api/models/tabularisai/ModernFinBERT?blobs=true` | HEAD = `b9b7b7b219a40fa4ed1b7161c812437df4bfc7a8` |
  | 2 | `api/models/answerdotai/ModernBERT-base?blobs=true` | base-model card/blob metadata |
  | 3 | `api/models/tabularisai/ModernFinBERT/revision/6c6de833…?blobs=true` | pinned-revision tree (all blobs/sizes) |
  | 4 | `tabularisai/ModernFinBERT/resolve/b9b7b7b2…/README.md` | HEAD card text (4,470 B) |

- Local file hashes/sizes recomputed from the cache snapshot; parameter count
  summed from the safetensors header only (no tensor load, no forward pass).
- Repo-side requirements read from `docs/plans/native-first-integration-roadmap.md`
  (I4 tests 1–2 and the 2026-12-10 sentiment disposition table),
  `docs/compliance/license-audit.md` (Q7), and the roster pins in
  `src/advisorai/phase0/runtime_qualification.py` /
  `src/advisorai/research/modelfabric.py`.

## Identity: pinned revision vs upstream HEAD

| | Pinned (roster + cache) | Upstream HEAD today |
|---|---|---|
| Repo | `tabularisai/ModernFinBERT` | same |
| Revision | `6c6de8332ea7f6824c0f8917358dce1e669c1710` | `b9b7b7b219a40fa4ed1b7161c812437df4bfc7a8` |
| `lastModified` (API) | 2025-11-25 | 2026-11-14 |
| Private / gated / disabled | false / false / false | false / false / false |
| Card license | `apache-2.0` | `apache-2.0` |
| `model.safetensors` | 598,442,860 B, git blob `d50f2ba5…`, LFS sha256 `498df8a37d2c2e6c8bb74561b7c670d8bdf37e7595c169b939d1a6825fa78dec` | **identical** blob, size, and LFS sha256 |
| `README.md` | 4,613 B, blob `69e1035f…` | 4,470 B, blob `1c397353…` |
| All other siblings | — | identical blobs/sizes to the pin |

The HEAD-vs-pin card diff is a single removed Discord-badge line; the
training-data and benchmark text is unchanged. So the pinned weights are
byte-identical to what upstream currently serves, but the roster pin must
stay at `6c6de833…` (a pin is a pin — HEAD moving is not in itself a reason
to re-pin, and nothing beyond the card changed).

Roster pins referencing this revision: `runtime_qualification.py` candidate
`modern-finbert` (`ModelFamily.MODERN_FINBERT`, task `FINANCE_SENTIMENT`,
output schema `sentiment(label,confidence)`, runtime pin transformers 5.5.4 /
torch 2.10.0+cpu) and `modelfabric.py` `SIZE_BLOCKED_CANDIDATES`. Note the
latter constant still reads `BLOCKED_SIZE_BUDGET` / "NOT downloaded" — that
label was already superseded by the 2026-12-10 measurement recorded in the
roadmap (weights downloaded once into the shared cache, inference measured);
the constant is stale documentation, not current state. This memo does not
change code.

## Files at the pinned revision

| File | Size (B) | Git blob (`HEAD…` short) | sha256 (local recompute) |
|---|---:|---|---|
| `model.safetensors` | 598,442,860 | `d50f2ba527e0…` | `498df8a37d2c2e6c8bb74561b7c670d8bdf37e7595c169b939d1a6825fa78dec` (= upstream LFS) |
| `config.json` | 1,388 | `5f95af67923d…` | `10a2bab03b002790b6229f8b38a2c61e115bb467706bd56db92c90452bffe3cb` |
| `tokenizer.json` | 3,583,228 | `2f4d8583e507…` | `6c8aaa9a542084f2457eab775d4eeb51f92a70c0fd9de28d5edb0ddec3c08d30` |
| `tokenizer_config.json` | 20,840 | `708dcd477ee1…` | `2966a59b9e9cf122279aec1249e22e5bc7ad8430c754e95031b13fd128d4e560` |
| `special_tokens_map.json` | 694 | `6bf65ea14185…` | `ea97ecdbcc73713039d8d64dbb05e3689495c96657fbd9a18f5bed381be81049` |
| `README.md` | 4,613 | `69e1035f39e4…` | `effd13979e9dbda7b210caea1c2d342373454d4c19a6f9a123b2c7949e359c78` |
| `ModernFinBERT.png` | 1,249,886 | `e13c7baebd02…` | `c0d116114cec58f0d2b3ccf0e59b8aee75f3039cfbfb003ec97def5061856b40` (= upstream LFS) |
| `.gitattributes` | 1,573 | `960810945738…` | `c338e5a27a938615038e0693240a3f7d5a15221162071bb4179f2f40e8d76d36` |

There is **no `LICENSE` file** in the repo at either revision; the license
exists only as the model-card field `license: apache-2.0` (API `cardData`
and the `license:apache-2.0` tag). That is normal for HF model repos, but it
means the Apache-2.0 claim rests on the publisher's card assertion, with no
license text shipped alongside the weights. The repo is public and ungated,
so no click-through terms apply.

## Architecture and tokenizer (from pinned `config.json`)

- `architectures: ["ModernBertForSequenceClassification"]`, `model_type: modernbert`,
  `transformers_version: 4.53.0`, `torch_dtype: float32`.
- 22 hidden layers, hidden size 768, 12 attention heads, intermediate size
  1152, vocab 50,368, `max_position_embeddings: 8192`, local attention 128,
  global attention every 3 layers (global RoPE θ 160,000 / local 10,000).
- Classification head: `classifier_pooling: mean`, GELU, no classifier bias,
  dropout 0.0. Labels: `0=bearish, 1=neutral, 2=bullish`
  (`label2id: {bearish:0, bullish:2, neutral:1}`) — matches the roster's
  `sentiment(label,confidence)` schema after the documented
  `bullish→positive / bearish→negative` normalization used in the 2026-12-10
  benchmark.
- Safetensors header: 138 tensors, **149,607,171 parameters** (≈149.6M fp32;
  consistent with 598,442,860 B of weights).
- Tokenizer: `PreTrainedTokenizerFast`, `model_max_length: 8192`,
  `model_input_names: [input_ids, attention_mask]`; special tokens
  `[CLS]=50281, [SEP]=50282, [PAD]=50283, [UNK]=50280, [MASK]=50284`
  (bos/eos ids follow `[CLS]`/`[SEP]`). The added-token decoder includes
  whitespace-run tokens (ids 50254–50276) and PII placeholders
  (`|||IP_ADDRESS|||`, `|||EMAIL_ADDRESS|||`, `|||PHONE_NUMBER|||`), i.e. a
  ModernBERT-base tokenizer with the usual redaction tokens. `special_tokens_map.json`
  is byte-identical (same git blob) to the base model's.

## License chain

- **This checkpoint:** card license `apache-2.0` at both the pin and HEAD.
  **Base model:** `answerdotai/ModernBERT-base` (the card's declared
  `base_model`) is likewise `apache-2.0`, public/ungated, at
  `8949b909ec900327062f0ebf497f51aef5e6f0c8` (GET 2). The weights chain
  ModernFinBERT → ModernBERT-base is Apache-2.0 at the card level on both
  hops; no gated or non-commercial checkpoint sits underneath.
- **What this does not establish:** that the fine-tuning data was itself
  permissively licensed (below), or that Tabularis AI held redistribution
  rights over every training record. A publisher's Apache-2.0 card label
  covers the publisher's own rights in what it published; it cannot license
  third-party data rights upstream of the fine-tune. This is exactly the
  gap `docs/compliance/license-audit.md` already recorded (Q7: "Do not bundle
  … ModernFinBERT without complete training-data review") — this memo
  confirms that gap from upstream sources and cannot close it, because the
  upstream record itself is what is missing the data.

## Training-data claims, as stated upstream

The pinned (and current) card states, verbatim:

> A fine-tuned financial sentiment analysis model based on **ModernBERT**, trained on synthetic and real financial data cleaned through an automated AI agentic pipeline. The model covers diverse financial domains including news, tweets, crypto, and macroeconomics, making it the most general-purpose financial sentiment classifier. Benchmark results show superior performance with up to 48% accuracy improvement over existing models across multiple financial datasets.

Card tags also declare `synthetic data` / `synthetic`. That is the **entire**
training-data disclosure. Specifically absent from the card and the API
record at both revisions:

- no dataset names, revisions, or HF dataset ids; `cardData` has no
  `datasets:` field;
- no record counts, date ranges, label definitions, or class balance;
- no identification of the synthetic-data generator model/provider or its
  output terms, and no description of the "automated AI agentic pipeline"
  (which model cleaned/labeled what, with what prompts or filters);
- no statement of the rights basis for the "real" portions (news/tweets) —
  e.g. whether any portion derives from datasets with
  non-commercial/share-alike terms, or from scraped/API content under
  provider terms;
- no train/eval split or decontamination statement relative to the
  benchmark sets below.

So the provenance question the license audit left open — *what data, under
what terms* — is unanswerable from upstream facts. The risk is symmetric:
there is also no upstream evidence of a contaminating non-permissive dataset.
"Undisclosed" is the finding, not "clean" and not "tainted".

### Upstream benchmark claims (unverified)

The card reports accuracy/F1/precision/recall/ROC-AUC on FIQA, Twitter, and
"JeanBaptiste" sets and claims "up to 48% accuracy improvement over existing
models". Transcribed as stated, the card's own tables also show
ModernFinBERT **not** best on every cell (e.g. Twitter accuracy 0.71 vs
`distilroberta_financial` 0.75; JeanBaptiste accuracy 0.74 vs 0.88), so the
headline claim is a best-case (FIQA vs older finbert variants), not a sweep.
No evaluation code, dataset revisions, prompts, or thresholding accompany
the tables; these numbers are publisher claims and were not reproduced here
(no-runs scope). They cannot substitute for the I4 test-2 evaluation on real
labeled headlines.

## Fit against I4 roster requirements

I4 needs, per roadmap tests 1–2 and the existing sentiment disposition, a
compact FinBERT-family sentiment candidate that (a) is exactly pinned with
weights/license/hashes and a native loader, (b) beats or usefully complements
a reproducible baseline on error + calibration + latency + net decision
utility, (c) fits the host resource budget with a deterministic fallback,
and (d) is cleared for qualification (and separately, for bundling).

| Requirement | Evidence | Verdict |
|---|---|---|
| Exact pin, hashes, native class, I/O shape (test 1 identity half) | Pin `6c6de833…`; weights sha256 above; `ModernBertForSequenceClassification`; mean-pooled `bearish/neutral/bullish` head; 8,192-token inputs | **Met** (metadata level) |
| One actual forward pass (test 1 runtime half) | Measured 2026-12-10 (PR #240 follow-up, roadmap table): runs under transformers 5.5.4/torch 2.10.0+cpu | Met previously; **not re-run here** (no-runs scope) |
| Baseline evaluation with error/calibration/net utility (test 2) | Only local evidence is a 12-headline **synthetic** tie (12/12 agreement with baseline); upstream FIQA/Twitter/JeanBaptiste tables are unverified publisher claims with no revisions or code | **Not met** — real-labeled-headline re-evaluation still outstanding (the second half of I4-MFB-PROV) |
| Resource fit / fallback (tests 2–3 context) | 598,442,860 B weights (149.6M params), 128.8 ms/headline CPU, 881 MiB peak RSS vs `finbert-minilm` 133,467,916 B / 34.6 ms / 505 MiB — 4.5× weights, 3.7× latency, 1.7× RSS for zero measured gain | **Poor fit** as primary; tolerable only as an off-default challenger |
| License/provenance qualification | Checkpoint + base model Apache-2.0 at card level; ungated; no LICENSE file shipped; training-data chain undisclosed (synthetic + real, "AI agentic pipeline", no datasets/terms) | **Not met** — cannot clear bundling/redistribution; internal research use of the cached pin is the ceiling |

## Recommendation

**DEFER — reject for the qualified/bundled roster; retain challenger-only.**

1. Keep `tabularisai/ModernFinBERT@6c6de8332ea7f6824c0f8917358dce1e669c1710`
   exactly as pinned (weights byte-identical to current upstream). Do not
   re-pin to HEAD `b9b7b7b2…` — only the card badge changed, and churn buys
   nothing.
2. `finbert-minilm` stays the primary fast-sentiment candidate per the
   existing disposition (this memo does not re-litigate its own separate
   PhraseBank-chain caveat in the license audit; neither model is cleared
   for bundling today).
3. Do not bundle, redistribute, or describe ModernFinBERT as qualified.
   Internal, research-only use of the already-cached pin (e.g. the pending
   real-headline re-evaluation) is unaffected by this memo.
4. Revisit conditions, any of which reopens the question: (i) upstream
   discloses training datasets with revisions and licenses — including the
   synthetic generator's terms and the rights basis for the real
   news/tweet portions; (ii) a preregistered evaluation on real labeled
   headlines shows a material gain over `finbert-minilm` (error/calibration,
   not just agreement) that justifies the 4.5× size cost and a legal review
   of the residual data-provenance risk; (iii) a gated/licensed commercial
   arrangement with Tabularis AI replaces the card-only assertion.

This closes the *upstream-facts* half of I4-MFB-PROV: the checkpoint is
identified, hashed, and Apache-2.0 at the card level on both the pin and
HEAD, and its training-data provenance is affirmatively undisclosed upstream
— which is why qualification stays deferred rather than adopted or dropped
outright (the cached pin costs nothing to keep as a challenger, and the
real-headline re-evaluation remains a separate, still-open half of the item).
