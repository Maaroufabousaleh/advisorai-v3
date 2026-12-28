# Kronos real-market multi-origin bench — 2026-12-13

## Status: BLOCKED — GPU run not executed (owner safety hold)

The GPU bench was **aborted before completion** under the documented laptop
safety hold (unexpected power-offs coinciding with GPU benchmarks; see
AGENTS.md / native-first roadmap, safety hold 2026-12-16). Per owner
instruction: no GPU workloads, no bench execution. **No results are reported
here — no numbers were fabricated, and partial worker output from the aborted
run was discarded.**

Machine-readable companion: `kronos-real-bench-2026-12-13.json` (status
`blocked_gpu_safety_hold`, empty results).

## What was completed (CPU-safe, commit 45ba72a)

- **Verdict-rule fix** in `scripts/run_kronos_real_bench.py:build_verdict`:
  superiority now requires JOINT dual-win origins (rank-IC win AND
  net-utility win in the same origin vs momentum-sign) > n_origins/2.
  Separate IC/utility majorities on disjoint origins no longer combine.
- **Derived seed thresholds**: per-origin agreement requires
  ceil(0.75 × n_seeds) seeds (n_seeds from the scored seed lists), and
  seed-stable origins must reach ceil(0.75 × n_origins). No hardcoded ≥6.
- **No Chronos auto-credit**: the reference model without seed data receives
  zero seed-agreement credit (previously auto-credited 6/8).
- **Ruff**: 6 errors fixed (F401 `os`, B023 loop closure, I001 ×2 import
  sorting, F841 ×2 unused vars) — `ruff check` clean.
- **Regression tests** in `tests/native_delivery/test_kronos_real_bench.py`
  (9 passed at commit time): probe case IC wins origins 0–4, utility wins
  3–7, joint 2/8 ⇒ NOT superior; Chronos no-auto-credit; seed thresholds
  derived from actual seed-list length (4-seed case).

## Prerequisites staged before the abort (for the eventual run)

- GPU venv recreated at `/tmp/gpu-bench-venv` with #308/#320 pins
  (torch 2.10.0+cu128, transformers 5.5.4, chronos-forecasting 3.0.0,
  pandas 2.2.2) — wiped with /tmp afterwards; recreate before rerun.
- Kronos upstream cloned at shiyu-coder/Kronos@67b630e (`/tmp/kronos-src`).
- Qlib provider rebuilt from Yahoo via `scripts/build_qlib_universe.py`
  (105 symbols, identical universe/failures to the 2026-12-13 manifest;
  manifest-verified fail-closed; CPU `--skip-gpu` smoke scored all
  8 origins × 48 assets with baselines only).
- Single-panel worker smokes (Kronos-small, Chronos-2-small) passed, then
  the full run was stopped on the safety hold.

## To execute when cleared

```
python scripts/build_qlib_universe.py --base <artifacts-base> --manifest-out <manifest>
python scripts/run_kronos_real_bench.py \
  --provider-root <artifacts-base> --manifest <manifest> \
  --kronos-src /tmp/kronos-src \
  --evidence-out docs/evidence/kronos-real-bench-2026-12-13.json
```

8 origins × 8 seeds, Kronos-small/base + Chronos-2-small reference +
flat/drift/momentum-sign baselines, corrected joint-win verdict.
