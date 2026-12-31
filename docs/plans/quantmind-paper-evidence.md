# QuantMind paper-evidence prototype

**Decision date:** 2026-12-31. **Status:** PLAN ONLY; RESEARCH ONLY; I6 /
[Phase 9](phase-09-controlled-expansion.md). Evaluate direct adaptation of a
small QuantMind paper-evidence component inside AdvisorAI's Research Brain
under [I6](native-first-integration-roadmap.md#i6--hermes-and-research-brain-actual-research-factory).
AdvisorAI will own and maintain the selected code in the existing research
package. This is a bounded, removable prototype, not a second research stack.

## Upstream and scope

The reviewed upstream revision is
[`10e9dbd`](https://github.com/LLMQuant/quant-mind/commit/10e9dbd0c7254edc5a091b852122ebe72e06092a)
(MIT). Before bringing code in, record the exact adapted files and revision;
preserve the upstream MIT licence and copyright notice in the adapted code and
in [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md); update the
[compliance inventory](../../configs/compliance/third-party-licenses.yaml); and
mark modified files. Review parser, dependency, and PDF/source rights
separately. Reuse the existing Scout, ModelGateway, research coordinator,
registry, and retrieval boundaries; do not add a second store, parser pipeline,
or research authority. Keep the prototype scoped to admitted PDFs; revisit
news, filings, and ETL individually after the pilot.

The prototype shares the
[I6-FULLTEXT access blocker](../evidence/roadmap-gaps-inventory-2026-12-29.md):
no rights-cleared full-text PDF is admitted yet, and abstract-only or
link-with-gap labelling stands until owner or publisher access is provided.

## First runnable slice

1. Start with one rights-cleared, explicitly versioned PDF. Admit it through
   the existing Scout and source policy, and record the document hash on its
   PaperCard. Bind parsing to those admitted bytes. Preserve physical pages
   and page-local spans even when a retrieval chunk crosses a page boundary.
2. Run one bounded extraction job through the existing model gateway for
   methods, results, and limitations. Treat model output as a draft. Resolve
   identifiers and page spans deterministically, and validate every quote
   against its cited physical page and span. Record source hash, parser and
   model revisions, prompt/config identity, cost, latency, and job outcome.
3. Store accepted findings through the existing registry, linked to the
   PaperCard, and retrieve them through the existing research access path. Show
   the source revision, physical page, and permitted excerpt so a reviewer can
   reproduce the citation. Submit hypotheses through the existing workflow for
   independent validation.

## Acceptance and promotion

- **Citation regression set:** reproduce the observed upstream citation
  regression
  ([`_paper_summary.py`](https://github.com/LLMQuant/quant-mind/blob/10e9dbd0c7254edc5a091b852122ebe72e06092a/quantmind/flows/_paper_summary.py#L193)),
  where a page-2 quote cited to page 1 was accepted when both pages shared a
  chunk. AdvisorAI must reject that citation and accept the same exact quote
  on page 2. Also reject invented quotes, unknown pages, wrong document hashes,
  and sources restricted to citation-only use.
- **One real admitted-PDF demonstration:** run extraction, registry
  persistence, and retrieval on one rights-cleared PDF. Hand-verify a small
  reference set of methods, results, and limitations; record missing or
  unsupported findings and whether each cited passage supports its claim
  independently of exact quote matching. Report the runnable command, source
  and output hashes, budgets, latency, and observed results. Verify repeat runs
  are idempotent, keeping one retrievable record per equivalent finding, and
  that a failed job leaves a clear outcome. Compare effort and value against
  the existing metadata-only workflow before expanding scope.
- **Promotion boundary:** the prototype remains research-only and yields
  typed artifacts through existing Research Brain interfaces. It gains no
  trading, order, credential, or admission authority.
