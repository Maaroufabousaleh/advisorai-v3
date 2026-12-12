<!-- First live weekly report (lifecycle-arm activation). Provenance: one
live GET /models via scripts/run_model_lifecycle.py --live (env-gated,
CredentialResolver scope DIRECT_LLM by name; no inference calls, no
benchmark spend). Previous snapshot: #311 gitignored snapshot
2026-12-12T00:35:43Z seeded from the #311 worktree artifacts, so this
diff is real (437 entries, 0 added/removed, no flips). Quarantine
overlay is empty because no tracked route flipped, was removed, or
became pricing-unverifiable; only untracked paid price changes appear
below. Scorecard input: none supplied — no qual-matrix results JSON is
committed in the repo, so the renderer omits that section rather than
fabricating one. Generated timestamps are UTC 2026-12-12 (local
2026-12-11); filename follows the activation brief date. -->

# Model lifecycle weekly report — 2026-12-12

- Generated: `2026-12-12T01:47:47.550799+00:00`
- Providers checked: `openrouter` (source: `live`)
- Snapshot at: `2026-12-12T01:47:47.550799+00:00` — 437 entries, 14 verified-free
- Tracked free routes: liquid/lfm-3-1.7b:free, meta/muse-ember-1.1:free, nvidia/nemotron-3.5-super-vl:free, openrouter/free
- Promotions applied: **none in v1** (report/overlay only; no hot-swap)

## New models

- none

## Deprecated / removed

- none

## Free→paid flips & pricing changes

- No flips.

Price changes (non-flip):
- `deepseek/deepseek-v4-pro` prompt: 4.3109e-07 → 4.0067e-07
- `deepseek/deepseek-v4-pro` completion: 1.5368e-06 → 1.558e-06
- `minimax/minimax-m3.1-flash` prompt: 7.5e-08 → 1.5e-07
- `minimax/minimax-m3.1-flash` completion: 3e-07 → 6e-07
- `minimax/minimax-m3.1-flash` input_cache_read: 7.5e-09 → 1.5e-08

## Quarantine overlay
- No routes quarantined.

## Promotion candidates (owner review; none applied)

- none

## Candidate screening (new free models; no auto-benchmark in v1)

Criteria (all must pass): verified-free (proven $0), context_length>=32768, not already tracked. Screening is list-only: no benchmarking, inference calls, or spend.

- No new verified-free models this period.

## Owner decisions pending

- No promotion candidates this week; v1 applies no promotions automatically.
