<!-- Weekly refresh 2026-12-29 (second run this date). Provenance: exactly
one live GET /models via scripts/run_model_lifecycle.py --live
(env-gated ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1, CredentialResolver
scope DIRECT_LLM by name, secrets.env parsed never sourced; no
inference calls, no benchmark spend) at 2026-12-29T05:52:23Z.
Baseline: committed summary from #342 (16e685f, snapshot
2026-12-29T01:59:37Z, 462 entries / 15 verified-free) plus its
gitignored snapshot in the #342 worktree. True added/removed/flip
diff computed offline snapshot-to-snapshot; this fresh worktree had
no prior snapshot, so the run's own report lists all 462 as "new"
and its summary differs from baseline only in timestamps — hence
the committed summary is left unchanged (no-change refresh).

Result: no catalogue change. 0 added, 0 removed, 0 free→paid flips,
verified-free set identical (15). Three non-flip pricing changes,
all on untracked paid variants. Quarantine overlay empty. Council
chain healthy: both tracked chain models remain verified-free. -->

# Model lifecycle weekly refresh — 2026-12-29 (05:52Z run)

- Generated: `2026-12-29T05:52:23.435713+00:00`
- Providers checked: `openrouter` (source: `live`, one catalogue GET)
- Baseline: #342 committed summary, snapshot `2026-12-29T01:59:37Z`
- Snapshot now: 462 entries, 15 verified-free — **unchanged vs baseline**

## Diff vs #342 baseline

- Added: **0**
- Removed: **0**
- Free→paid flips: **none**
- Verified-free: 15 → 15, set identical (no additions, no removals):
  google/gemma-4-26b-a4b-it:free, google/gemma-4-31b-it:free,
  liquid/lfm-3-1.7b:free,
  nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free,
  nvidia/nemotron-3-ultra-550b-a55b:free,
  nvidia/nemotron-3.5-lightning:free,
  nvidia/nemotron-3.5-super-vl:free, openrouter/free,
  particle-ai/particle-1:free, prime-intellect/intellect-4:free,
  recursive/flint-v1.1:free, scaledown/toolcall:free,
  z-ai/glm-5.3:free, ~recursive/flint-latest:free,
  ~z-ai/glm-latest:free

## Pricing changes (non-flip, untracked paid variants only)

- `deepseek/deepseek-v4.1-flash-1214:batch` prompt: 2.3e-08 → 3.8e-08
- `google/gemma-4-31b-it` prompt: 8e-08 → 9e-08
- `google/gemma-4-31b-it` completion: 1.33e-07 → 1.5e-07

## Quarantine overlay

- No routes quarantined (quarantined_count 0, hot_swap false).

## Council chain health

- `nvidia/nemotron-3.5-super-vl:free` — still verified-free ✓
- `liquid/lfm-3-1.7b:free` — still verified-free ✓
- Tracked chain (super-vl primary, lfm, openrouter/free alias)
  intact; no promotion or routing action taken or needed.

## Summary file

- `configs/models/model-catalogue-summary.json` unchanged: the
  refreshed run's summary differed from baseline only in
  `generated_at`/`snapshot_at`, so the #342 summary stands.
