<!-- Weekly refresh 2026-12-29 (third run this date; follows #359).
Provenance: exactly one live GET /models via
scripts/run_model_lifecycle.py --live
(env-gated ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1, CredentialResolver
scope DIRECT_LLM by name, secrets.env parsed never sourced/printed;
no inference calls, no qualify_candidate live legs, no benchmark
spend) at 2026-12-29T09:45:51Z, CPU-only serial
(CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1,
nice -n 15). Baseline: #342 snapshot 2026-12-29T01:59:37Z
(462 entries / 15 verified-free; gitignored snapshot seeded into
this worktree's artifacts/model-catalogue/ so the script's own
snapshot-to-snapshot diff is the true added/removed/flip diff).
New snapshot sha256
274aeadc5335211983f890bc9b6d2659e6be6b31ed6e21583650df5c3884c25b
(463 lines incl. header); baseline snapshot sha256
ec2b25ab48df5960184f03801a4dac2157d199eafa62ccd1bacd0a8826d3f31e.
Offline re-diff (diff_snapshots + screen_candidates, no network)
confirms the script output exactly; sidecar:
model-lifecycle-weekly-2026-12-29-refresh2.json.

Result: no catalogue change vs baseline. 0 added, 0 removed,
0 free->paid flips, verified-free set identical (15).
11 non-flip pricing field changes on 6 untracked paid variants
(verified-free false at both snapshots). Quarantine overlay empty.
Council chain healthy: both tracked chain models still
verified-free. Shadow-mode only; no promotions, no config changes
(flips: none). Per #359 precedent the committed summary
(configs/models/model-catalogue-summary.json) is left unchanged:
the refreshed run's summary differs only in timestamps and
added_count (462->0, the true seeded diff), with entry_count,
verified-free set and flips identical. -->

# Model lifecycle weekly refresh — 2026-12-29 (09:45Z run, refresh2)

- Generated: `2026-12-29T09:45:51.380317+00:00`
- Providers checked: `openrouter` (source: `live`, one catalogue GET; zero inference calls)
- Baseline: #342 snapshot `2026-12-29T01:59:37Z`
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

11 pricing fields across 6 paid models (all verified-free false at
baseline and now; prompt/completion shown, cache-read fields also
moved in the generated report):

- `deepseek/deepseek-v4.1-flash-1214` prompt: 2e-08 → 1.5e-08; completion: 1e-07 → 6e-08
- `deepseek/deepseek-v4.1-flash-1214:batch` prompt: 2.3e-08 → 3.8e-08
- `google/gemma-4-26b-a4b-it` prompt: 6.375e-08 → 7.5e-08; completion: 1.9125e-07 → 2.25e-07
- `google/gemma-4-31b-it` prompt: 8e-08 → 8.3e-08; completion: 1.33e-07 → 1.39e-07
- `thinkingmachines/inkling-2-small` prompt: 1.5e-07 → 1.9e-07; completion: 5e-07 → 1.5e-06
- `~deepseek/deepseek-flash-latest` prompt: 2e-08 → 1.5e-08; completion: 1e-07 → 6e-08

## Screening (`screen_candidates`, per-task profiles)

No newly added verified-free models, so no candidates to adjudicate:
extraction 0 verdicts / 0 candidates; short-reasoning 0/0;
coding 0/0; long-context 0/0; typed-decision 0/0. No priced
candidates appeared; nothing dispatched, nothing promoted.

## Quarantine overlay

- No routes quarantined (quarantined_count 0, hot_swap false,
  previous_snapshot_at `2026-12-29T01:59:37Z`).

## Council chain health

- `nvidia/nemotron-3.5-super-vl:free` — still verified-free ✓
- `liquid/lfm-3-1.7b:free` — still verified-free ✓
- Tracked chain (super-vl primary, lfm, openrouter/free alias)
  intact; no promotion or routing action taken or needed.

## Command & safety

```
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 15 \
  env ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1 \
  python scripts/run_model_lifecycle.py --live --secrets <secrets.env path>
```

Single catalogue GET at `2026-12-29T09:45:51Z` (before/after
`09:45:45Z`/`09:45:52Z`); zero inference dispatches. Shadow-mode
only; no promotions, no config changes.

## Summary file

- `configs/models/model-catalogue-summary.json` unchanged per #359
  precedent (no-change refresh): refreshed summary differed only
  in `generated_at`/`snapshot_at`/`added_count` (462→0 true diff),
  entry/free/flip fields identical, so the #342 summary stands.
