# I5-SPLITFIX evidence — split/dividend/renamed PIT fixture (2026-12-29)

Maps to inventory item **I5-SPLITFIX** (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
ranked CPU queue #2): *"One offline test-fixture slice: synthetic
split+dividend+renamed/inactive symbols through the existing PIT loaders,
fail-closed on look-ahead. No market data needed."* This slice delivers that
fixture leg only; it does not close the I5 demo (real bars, amendment chain,
and macro legs remain as inventoried) and makes no PAPER-ADMITTED claim.

## What was built

- `tests/point_in_time/fixtures/i5_splitdiv_fixture.json`
  (sha256 `aef156f76cf1310a7a95a7514de0e9f23cf9d19a8c1a04f1f328f162b6520e8f`):
  synthetic-only raw bars + `CorporateAction` records + instrument validity
  windows for five symbols. No network, no credentials, no market data.
- `src/advisorai/lake/corporate_actions.py` (`pit_adjusted_series`): derives
  split/dividend factors from actions *known at the cutoff*
  (`first_available_at`/`ingested_at <= as_of`) instead of trusting a vendor
  hindsight-adjusted series. Split ratio `r`: pre-effective price ×`1/r`,
  volume ×`r` (same convention as the account ledger's `apply_split`).
  Dividend `D`: pre-ex price ×`(prior_close − D)/prior_close`. Fail-closed on
  unavailable bars, mixed instruments, non-increasing dates, unsupported
  action types, and dividends ≥ prior close.

## Fixture legs and hand-computed expectations

| Leg | Event | Final adjusted series (hand-computed) |
|---|---|---|
| DIVCO | $2.00 dividend, ex 2024-01-04, prior close 100 → factor 0.98 | closes 96.04, 98, 98, 99; ex-date adjusted return 0% vs raw −2% |
| SPLTY | 4-for-1 split, effective 2024-02-05 | closes 99, 100, 101, 102, 103; volumes ×4 pre-split; split-day adjusted return +1/101 vs raw −74.75% |
| OLDCO→NEWCO | rename at 2024-03-01 (valid_to exclusive) | registry resolves OLDCO before, NEWCO at/after |
| DELCO | inactive, valid_to 2024-02-01 | resolves before, `KeyError` at/after |

No-lookahead proofs: a frame cut before an action's `first_available_at`
keeps raw unadjusted closes (factor 1); `EquityDailyCouncil` blocks with
`corporate_action_unavailable_at_cutoff`; `SnapshotBuilder` rejects the full
observation set at an early cutoff; `pit_adjusted_series` raises
`PointInTimeViolation` for bars unavailable at the cutoff. An *announced*
(not-yet-effective) split may restate pre-split bars — that is knowledge at
the cutoff, pinned by test.

## Verification (CPU-serial, targeted)

```
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  nice -n 15 python -m pytest tests/point_in_time/test_i5_split_dividend_fixture.py -q
# 9 passed

python -m pytest tests/point_in_time/ tests/data/test_lake_query.py \
  tests/expansion/test_controlled_expansion.py -q
# 26 passed

python -m ruff check src/advisorai/lake/corporate_actions.py \
  src/advisorai/lake/__init__.py tests/point_in_time/test_i5_split_dividend_fixture.py
# All checks passed
```
