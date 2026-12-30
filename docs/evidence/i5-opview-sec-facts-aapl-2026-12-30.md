# I5-OPVIEW evidence — pinned AAPL SEC company-facts snapshot through the operator view (2026-12-30)

Maps to inventory item **I5-OPVIEW** (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
ranked CPU queue #14; roadmap L307–311): *"One slice: push an existing pinned SEC
snapshot (e.g. AAPL) through the operator-view path and record the field/dedup/correction
evidence. Display-rights-limited fields stay link-only."* The operator view now loads the
existing hash-verified SEC company-facts snapshot through its established read-only
projection path; this memo records the rendered fields, deduplication and correction
history. It makes no PAPER-ADMITTED or venue claim and does not close I5.

## Change and path

- Worktree `/tmp/omp-i5-opview` (branch `omp/i5-opview`, from `origin/main` `e2b1782`).
- `DashboardProjection.sec_facts()` (`src/advisorai/api/dashboard.py`) projects a snapshot
  directory configured by `ADVISORAI_SEC_FACTS_SNAPSHOT_DIR` (or the
  `sec_facts_snapshot_dir` constructor argument). It reuses the existing fail-closed
  `advisorai.features.sec_pit.verify_snapshot()` contract (normalized payload hash,
  manifest fact count, raw companyconcept/submissions hashes) and never renders rows from
  an unverified snapshot: a missing/unconfigured directory returns `None` (HTTP 404), an
  integrity failure raises `SnapshotIntegrityError` (HTTP 503). No second loader, store,
  or fetch convention was added.
- API: `GET /api/v1/dashboard/sec-facts` returns `SecFactsView` (snapshot identity/links/
  provenance/coverage + `SecFactView` rows). The React operator console (`Data & models`)
  renders the same endpoint in a new read-only SEC company-facts panel; the build
  (`tsc -b && vite build`) passes.
- Tests: `tests/api/test_sec_facts_operator_view.py` (5 tests) covers field population,
  dedup, correction history, fail-closed tamper handling (503), absent snapshot (404), and
  environment wiring.

## Snapshot provenance and pin check

The December 10 raw bytes live out of tree by design (`scripts/fetch_sec_facts_pit_snapshot.py`
writes them to a gitignored snapshot dir; only the hash-pinned manifest travels in
`docs/evidence/i5-sec-facts-aapl-assets-manifest.json`). The same public, keyless SEC
endpoint was re-fetched once on 2026-12-30 with the declared User-Agent only (2 GETs, no
key read or sent, CPU-only serial safety env) using the existing producer script:

```bash
PYTHONPATH=src /mnt/c/projects/advisorai-v3/.venv/bin/python scripts/fetch_sec_facts_pit_snapshot.py \
  --ticker AAPL --cik 0000320193 --taxonomy us-gaap --concept Assets --unit USD --limit 16 \
  --user-agent "AdvisorAI research research@example.invalid" \
  --out /tmp/omp-i5-opview-snapshot/aapl-assets
```

| Document | Fresh bytes (2026-12-30) | SHA-256 | Matches 2026-12-10 pin? |
|---|---|---|---|
| companyconcept (`us-gaap/Assets`) | 20,242 | `72602d245bc4962e457a31e1f739aaefe19839dc51883700d9940595e4a39957` | **yes** (byte-identical) |
| submissions (`CIK0000320193`) | 163,474 | `221a81c10669d7a810d5ced67d05a99b87751a0ea497564b2c52ac51786ee0b6` | no (`ca5b426d…780a` on 2026-12-10) |
| normalized facts (`normalized_facts.json`) | 16 rows | `f54d21861643814b9db52c571f64b3d2bbcab710e533162181189eed50b82b46` | **yes** (identical normalized payload) |

The submissions recent window churned between 2026-12-10 and 2026-12-30 (same hash as the
2026-12-29 EdgarTools diff memo), but the normalized payload hash equals the pinned
manifest exactly: all 16 rows, values, PIT acceptance timestamps and coverage summary are
the pinned AAPL snapshot. The snapshot directory remains out of tree and uncommitted.

## Rendered operator-view output

Produced by `DashboardProjection(sec_facts_snapshot_dir=Path("/tmp/omp-i5-opview-snapshot/aapl-assets"))
.sec_facts().model_dump(mode="json")` (the endpoint response body):

```json
{
  "acceptance_fallback_count": 0,
  "acceptance_source_url": "https://data.sec.gov/submissions/CIK0000320193.json",
  "cik": "0000320193",
  "concept": "Assets",
  "coverage_note": "most-recent rows of one concept/unit series; acceptance times joined from the submissions recent window, older accessions use the flagged end-of-filed-date fallback",
  "display_rights": "SEC EDGAR XBRL company-facts public data: numeric values, timestamps and source links are displayed; filing body text stays link-only and is never reproduced.",
  "duplicate_rows_skipped": 0,
  "earliest_published_at": "2025-01-31T11:01:27Z",
  "fact_count": 16,
  "forms": {"10-K": 4, "10-Q": 12},
  "latest_published_at": "2026-11-03T13:05:15Z",
  "max_gap_between": ["0000320193-26-000020", "0000320193-26-000026"],
  "max_gap_days": 95.12792824074074,
  "normalized_sha256": "f54d21861643814b9db52c571f64b3d2bbcab710e533162181189eed50b82b46",
  "period_end_range": ["2024-09-28", "2026-09-26"],
  "raw_sha256": "72602d245bc4962e457a31e1f739aaefe19839dc51883700d9940595e4a39957",
  "rendered_fact_count": 16,
  "restated_period_count": 2,
  "restated_periods": ["2024-09-28", "2025-09-27"],
  "retrieved_at": "2026-12-30T20:58:55.212998Z",
  "source": "sec_edgar_companyconcept",
  "source_url": "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json",
  "submissions_raw_sha256": "221a81c10669d7a810d5ced67d05a99b87751a0ea497564b2c52ac51786ee0b6",
  "taxonomy": "us-gaap",
  "ticker": "AAPL",
  "unit": "USD",
  "unusable_rows_skipped": 0,
  "view_duplicate_rows_skipped": 0
}
```

Rendered fact rows (all 16; `published_at` equals `first_available_at` for every row):

| accession | form | period_end | value (USD) | published_at = first_available_at (UTC) | restated period | previous accession | value changed |
|---|---|---|---|---|---|---|---|
| 0000320193-25-000008 | 10-Q | 2024-09-28 | 364980000000 | 2025-01-31T11:01:27Z | yes | — | — |
| 0000320193-25-000008 | 10-Q | 2024-12-28 | 344085000000 | 2025-01-31T11:01:27Z | no | — | — |
| 0000320193-25-000057 | 10-Q | 2024-09-28 | 364980000000 | 2025-05-02T10:00:46Z | yes | 0000320193-25-000008 | no |
| 0000320193-25-000057 | 10-Q | 2025-03-29 | 331233000000 | 2025-05-02T10:00:46Z | no | — | — |
| 0000320193-25-000073 | 10-Q | 2024-09-28 | 364980000000 | 2025-08-01T10:00:42Z | yes | 0000320193-25-000057 | no |
| 0000320193-25-000073 | 10-Q | 2025-06-28 | 331495000000 | 2025-08-01T10:00:42Z | no | — | — |
| 0000320193-25-000079 | 10-K | 2024-09-28 | 364980000000 | 2025-10-31T10:01:26Z | yes | 0000320193-25-000073 | no |
| 0000320193-25-000079 | 10-K | 2025-09-27 | 359241000000 | 2025-10-31T10:01:26Z | yes | — | — |
| 0000320193-26-000006 | 10-Q | 2025-09-27 | 359241000000 | 2026-01-30T11:01:32Z | yes | 0000320193-25-000079 | no |
| 0000320193-26-000006 | 10-Q | 2025-12-27 | 379297000000 | 2026-01-30T11:01:32Z | no | — | — |
| 0000320193-26-000013 | 10-Q | 2025-09-27 | 359241000000 | 2026-05-01T10:01:00Z | yes | 0000320193-26-000006 | no |
| 0000320193-26-000013 | 10-Q | 2026-03-28 | 371082000000 | 2026-05-01T10:01:00Z | no | — | — |
| 0000320193-26-000020 | 10-Q | 2025-09-27 | 359241000000 | 2026-07-31T10:01:02Z | yes | 0000320193-26-000013 | no |
| 0000320193-26-000020 | 10-Q | 2026-06-27 | 383266000000 | 2026-07-31T10:01:02Z | no | — | — |
| 0000320193-26-000026 | 10-K | 2025-09-27 | 359241000000 | 2026-11-03T13:05:15Z | yes | 0000320193-26-000020 | no |
| 0000320193-26-000026 | 10-K | 2026-09-26 | 404548000000 | 2026-11-03T13:05:15Z | no | — | — |

Every row carries `ticker`, `concept`, `taxonomy`, `unit`, `value`, `period_end`,
`effective_at`, `published_at`, `first_available_at`, `accession_number`, `form`,
`fiscal_year`/`fiscal_period`/`frame` (null when absent in XBRL, never invented), `vintage`,
`acceptance_filing_date_fallback`, `restated_period`, `previous_accession_number`,
`value_changed_from_previous`, and `source_url`; `filing_index_url` is non-empty for all
16 rows (derived deterministically from CIK + accession, e.g.
`https://www.sec.gov/Archives/edgar/data/320193/000032019325000008/0000320193-25-000008-index.htm`).
Full first/last row JSON (as returned by the endpoint):

```json
[
  {
    "acceptance_filing_date_fallback": false,
    "accession_number": "0000320193-25-000008",
    "concept": "Assets",
    "effective_at": "2024-09-28T00:00:00Z",
    "filing_index_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019325000008/0000320193-25-000008-index.htm",
    "first_available_at": "2025-01-31T11:01:27Z",
    "fiscal_period": "Q1",
    "fiscal_year": 2025,
    "form": "10-Q",
    "frame": null,
    "period_end": "2024-09-28",
    "previous_accession_number": null,
    "published_at": "2025-01-31T11:01:27Z",
    "restated_period": true,
    "source_url": "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json",
    "taxonomy": "us-gaap",
    "ticker": "AAPL",
    "unit": "USD",
    "value": "364980000000",
    "value_changed_from_previous": null,
    "vintage": "0000320193-25-000008"
  },
  {
    "acceptance_filing_date_fallback": false,
    "accession_number": "0000320193-26-000026",
    "concept": "Assets",
    "effective_at": "2026-09-26T00:00:00Z",
    "filing_index_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/0000320193-26-000026-index.htm",
    "first_available_at": "2026-11-03T13:05:15Z",
    "fiscal_period": "FY",
    "fiscal_year": 2026,
    "form": "10-K",
    "frame": "CY2026Q3I",
    "period_end": "2026-09-26",
    "previous_accession_number": null,
    "published_at": "2026-11-03T13:05:15Z",
    "restated_period": false,
    "source_url": "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json",
    "taxonomy": "us-gaap",
    "ticker": "AAPL",
    "unit": "USD",
    "value": "404548000000",
    "value_changed_from_previous": null,
    "vintage": "0000320193-26-000026"
  }
]
```

## Field, dedup, correction and PIT checks

- **Field population:** 16/16 rows have non-empty `ticker`, `concept`, `value`,
  `period_end`, `published_at`, `first_available_at`, `source_url`, `filing_index_url`;
  snapshot identity/coverage fields populated (above).
- **Deduplication:** collector-level `duplicate_rows_skipped=0`,
  `unusable_rows_skipped=0`; operator-view `view_duplicate_rows_skipped=0`;
  `rendered_fact_count=16 == fact_count=16`; the 16 `(accession_number, period_end)` keys
  are unique (16/16). The projection dedups on the collector's exact key
  `(accession_number, period_end)` and reports any repeats it drops; the test fixture with
  6 payload rows (one repeated row) renders 5 rows with `view_duplicate_rows_skipped=1`
  and preserves the manifest's `duplicate_rows_skipped=3`.
- **Correction history:** `restated_periods = ["2024-09-28", "2025-09-27"]` (4 and 5
  vintages respectively). Each later vintage carries `previous_accession_number` chaining
  to the prior accepted accession, and `value_changed_from_previous=false` for every AAPL
  comparative re-filing (identical values; the AAPL window has no `10-K/A`/`10-Q/A`, as
  recorded by I5-AMEND). The synthetic `10-K/A` fixture test proves a changed value sets
  `value_changed_from_previous=true`.
- **Publication / first-available (PIT):** all 16 rows have
  `first_available_at == published_at` (SEC acceptance timestamp joined from submissions;
  `acceptance_fallback_count=0`) and never precede `period_end` (`True` assertion over all
  rows). At cutoff `2026-11-02T00:00:00Z` only 14 rows / 8 periods are visible; at the
  `2026-11-03T13:05:15Z` acceptance all 16 rows / 9 periods are visible (the `2026-09-26`
  period appears only at acceptance, and `2025-09-27` is restated at acceptance).
- **Display rights / licensed coverage:** SEC EDGAR XBRL company-facts are public
  government data (declared User-Agent, fair-access limits). The view displays numeric
  facts, PIT timestamps, coverage metadata and source links only; filing body text is
  link-only and never reproduced (explicit in `display_rights`). Coverage is one bounded
  concept/unit series (`us-gaap/Assets` USD, 16 most-recent rows, 4×10-K + 12×10-Q,
  periods 2024-09-28→2026-09-26, max gap 95.13 days); it is not full-history or
  full-text coverage.

## Verification run

- `pytest tests/api/test_sec_facts_operator_view.py -q` → **5 passed**.
- `pytest tests/api/test_dashboard.py tests/api/test_session_traces.py tests/api/test_research_inspection.py -q`
  → **27 passed**.
- `ruff check src/advisorai/api/dashboard.py tests/api/test_sec_facts_operator_view.py`
  → **All checks passed**.
- `npm ci && npm run build` in `dashboard/` → **built successfully** (`tsc -b && vite build`).
- Safety env for every run: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
  OPENBLAS_NUM_THREADS=1 nice -n 15`.

## Honest gaps

- This slice qualifies the SEC company-facts leg through the operator view only; the
  roadmap's news/paper-feed and paywalled/unavailable intake legs remain open, and I5 stays
  OPEN (no PAPER admission).
- The real AAPL window contains no amendments, so changed-value correction history is
  covered only by the labeled synthetic fixture test; the real snapshot's correction
  history is comparative-column vintages with unchanged values.
- Snapshots stay out of tree by design; without `ADVISORAI_SEC_FACTS_SNAPSHOT_DIR` the
  endpoint returns 404 and the console shows an explicit unconfigured state (never
  synthetic rows).
- No browser screenshot was captured; the operator panel is wired to the verified
  endpoint and the dashboard build passes.
