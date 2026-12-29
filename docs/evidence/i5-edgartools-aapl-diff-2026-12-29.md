# I5-EDGARTOOLS evidence — EdgarTools 6.8.0 vs AdvisorAI SEC pipeline on the pinned AAPL snapshot (2026-12-29)

Maps to inventory item **I5-EDGARTOOLS** (`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`,
ranked CPU queue #5; roadmap Tool choices leg, L291–292/L573): *"One isolated-venv
slice: parse the already-pinned AAPL snapshot with EdgarTools, diff fields/cutoffs
vs `docs/evidence/i5-sec-edgar-aapl-manifest.json`, record verdict memo. No keys."*
The direct SEC path stays authoritative either way; this memo closes the
comparison leg only. It makes no PAPER-ADMITTED claim and does not close I5.

## Method and pins

- Worktree `/tmp/omp-i5-edgartools` (branch `omp/i5-edgartools`, from
  `origin/main` 23d7d54); sidecar venv `/tmp/omp-edgartools-venv` (Python 3.12.3,
  **edgartools 6.8.0**, MIT (`License-Expression: MIT`), PyPI classifier
  "Development Status :: 4 - Beta"). 36 distributions, 376 MB on disk
  (pandas/pyarrow/numpy stack). **Main lock untouched**: `uv.lock`/`pyproject.toml`
  unchanged; EdgarTools exists only in the sidecar venv.
- Safety env for every run: `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1
  MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`, `nice -n 15`.
- The pinned manifests store hashes, not raw bytes (raws live out of tree by
  design, see `scripts/fetch_sec_facts_pit_snapshot.py`), so a literal offline
  parse of the December bytes from the repo alone is impossible. Instead the
  eval re-fetched the same three documents once (below) and verified identity
  against the pins before diffing. Result: the companyconcept bytes are
  **byte-identical to the pin** (20,242 B, `raw_sha256=72602d24…9957`), so the
  facts diff below *is* a diff against the pinned snapshot. The submissions
  recent window has churned since 2026-12-10 (163,474 B vs pinned 163,708 B,
  `sha256=221a81c1…ee0b6` vs `ca5b426d…780a`), but both legs' normalized
  payloads still hash-identical to their pins (`normalized_sha256` facts
  `f54d2186…82b46`, filings `7b81c9d9…2be3` — verified by re-running our
  normalizers on the fresh bytes).
- Exactly **3 SEC GETs** on the wire (canonical declared User-Agent
  `AdvisorAI research research@example.invalid`, no key read or sent;
  attempt 1 fetched submissions then crashed client-side on a wrong kwarg
  before GET 2, and the successful run reused those stored bytes — total wire
  GETs still 3):

  | # | URL | Via | Bytes | SHA-256 |
  |---|---|---|---|---|
  | 1 | `data.sec.gov/submissions/CIK0000320193.json` | our `fetch_submissions` | 163,474 | `221a81c1…ee0b6` |
  | 2 | `data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/Assets.json` | our `fetch_companyconcept` | 20,242 | `72602d24…9957` (= pin) |
  | 3 | `data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json` | EdgarTools `download_company_facts_from_sec` under `set_identity(same UA)` | 3,859,360 (canonical re-serialization) | `318ec415…f45f` (re-serialized, not wire bytes) |

- Offline parses after the fetches: ours via `normalize_companyconcept`
  (limit 16) and `normalize_submissions` (forms 10-K/10-Q/10-K/A/10-Q/A,
  limit 12) — the exact call shapes of the fetch scripts; EdgarTools via
  `EntityFactsParser.parse_company_facts` (companyfacts dict) and
  `parse_entity_submissions` (submissions dict). No network in the parse
  phase; `Company("AAPL")` ticker lookup and `get_filings()` full-load were
  deliberately not used (CIK-addressed, dict-fed entry points only).
- Reproduce: `scripts/evaluate_edgartools_aapl.py` (committed with this memo)
  re-runs the whole comparison and reuses stored raws on re-run (validated
  2026-12-29: all-zero new GETs, substantively identical output). Exact
  commands:

  ```bash
  uv venv /tmp/omp-edgartools-venv --python 3.12
  uv pip install --python /tmp/omp-edgartools-venv/bin/python edgartools==6.8.0
  /tmp/omp-edgartools-venv/bin/python scripts/evaluate_edgartools_aapl.py \
      --user-agent "AdvisorAI research research@example.invalid" \
      --out /tmp/omp-i5-edgartools-snapshot
  ```

- Full per-row machine evidence: `docs/evidence/i5-edgartools-aapl-diff-2026-12-29.json`
  (sha256 `20f82bae…bd34`).

## Facts leg — field diff (our 16 pinned `us-gaap/Assets` USD rows)

EdgarTools parses the **companyfacts** document (all concepts/taxonomies,
25,604 facts total; `us-gaap:Assets`/USD = 148 rows of full history incl.
8-K/10-K/A comparative rows our bounded slice excludes by design/choice).
Keyed on (accession, period_end), all 16 pinned rows are present and agree:

| Field | Ours (`sec_facts_pit`) | EdgarTools 6.8.0 (`FinancialFact`) | Agreement |
|---|---|---|---|
| value (`val`) | companyconcept `val` | companyfacts `val` → `value`/`numeric_value` | **16/16** |
| form | `form` | `form_type` | **16/16** |
| fiscal year / period | `fy`/`fp` | `fiscal_year`/`fiscal_period` | **16/16** |
| unit | USD (selected series) | USD (only unit for Assets) | **16/16** |
| period end | `end` → `period_end`, `effective_at` | `period_end` (date) | **16/16** |
| period start | not retained (instant concept) | `period_start=None`, `period_type=instant` | consistent (9 rows carry `frame`, 0 carry start, both sides) |
| **frame** | `frame` retained (9/16 rows, e.g. `CY2026Q3I`) | **dropped** — companyfacts rows have no `frame`; `FinancialFact` has no frame field | **0/9 present** (endpoint difference, not a parse error) |
| **acceptance / availability** | `published_at`=`first_available_at`= accession **acceptanceDateTime** joined from submissions (0 fallbacks) | **`filing_date` only** (`datetime.date` from `filed`); no acceptance timestamp field anywhere in the facts model | **missing — see cutoff diff** |
| provenance | raw bytes pinned (`raw_sha256`, `normalized_sha256`) | `download_company_facts_from_sec` returns a parsed dict; wire bytes/hash discarded | **absent** |

Per-row values (all `val`/`form`/`fy`/`fp`/`unit` agree; hours = acceptance
minus EdgarTools' date at UTC midnight):

| Accession | Period end | Value (USD) | Form/FY/FP | Frame (ours) | Acceptance (ours = `published_at`) | EdgarTools `filing_date` | Hours after midnight |
|---|---|---|---|---|---|---|---|
| 0000320193-25-000008 | 2024-09-28 | 364,980,000,000 | 10-Q/2025/Q1 | — | 2025-01-31T11:01:27Z | 2025-01-31 | 11.02 |
| 0000320193-25-000008 | 2024-12-28 | 344,085,000,000 | 10-Q/2025/Q1 | CY2024Q4I | 2025-01-31T11:01:27Z | 2025-01-31 | 11.02 |
| 0000320193-25-000057 | 2024-09-28 | 364,980,000,000 | 10-Q/2025/Q2 | — | 2025-05-02T10:00:46Z | 2025-05-02 | 10.01 |
| 0000320193-25-000057 | 2025-03-29 | 331,233,000,000 | 10-Q/2025/Q2 | CY2025Q1I | 2025-05-02T10:00:46Z | 2025-05-02 | 10.01 |
| 0000320193-25-000073 | 2024-09-28 | 364,980,000,000 | 10-Q/2025/Q3 | — | 2025-08-01T10:00:42Z | 2025-08-01 | 10.01 |
| 0000320193-25-000073 | 2025-06-28 | 331,495,000,000 | 10-Q/2025/Q3 | CY2025Q2I | 2025-08-01T10:00:42Z | 2025-08-01 | 10.01 |
| 0000320193-25-000079 | 2024-09-28 | 364,980,000,000 | 10-K/2025/FY | CY2024Q3I | 2025-10-31T10:01:26Z | 2025-10-31 | 10.02 |
| 0000320193-25-000079 | 2025-09-27 | 359,241,000,000 | 10-K/2025/FY | — | 2025-10-31T10:01:26Z | 2025-10-31 | 10.02 |
| 0000320193-26-000006 | 2025-09-27 | 359,241,000,000 | 10-Q/2026/Q1 | — | 2026-01-30T11:01:32Z | 2026-01-30 | 11.03 |
| 0000320193-26-000006 | 2025-12-27 | 379,297,000,000 | 10-Q/2026/Q1 | CY2025Q4I | 2026-01-30T11:01:32Z | 2026-01-30 | 11.03 |
| 0000320193-26-000013 | 2025-09-27 | 359,241,000,000 | 10-Q/2026/Q2 | — | 2026-05-01T10:01:00Z | 2026-05-01 | 10.02 |
| 0000320193-26-000013 | 2026-03-28 | 371,082,000,000 | 10-Q/2026/Q2 | CY2026Q1I | 2026-05-01T10:01:00Z | 2026-05-01 | 10.02 |
| 0000320193-26-000020 | 2025-09-27 | 359,241,000,000 | 10-Q/2026/Q3 | — | 2026-07-31T10:01:02Z | 2026-07-31 | 10.02 |
| 0000320193-26-000020 | 2026-06-27 | 383,266,000,000 | 10-Q/2026/Q3 | CY2026Q2I | 2026-07-31T10:01:02Z | 2026-07-31 | 10.02 |
| 0000320193-26-000026 | 2025-09-27 | 359,241,000,000 | 10-K/2026/FY | CY2025Q3I | 2026-11-03T13:05:15Z | 2026-11-03 | 13.09 |
| 0000320193-26-000026 | 2026-09-26 | 404,548,000,000 | 10-K/2026/FY | CY2026Q3I | 2026-11-03T13:05:15Z | 2026-11-03 | 13.09 |

Restatements: both sides retain every vintage (period 2024-09-28 appears 4×,
2025-09-27 5× in our 16; EdgarTools' raw fact list and default `to_dataframe()`
both keep all 148 Assets rows — no silent dedup observed on this slice). Note
EdgarTools' default dataframe export carries **no** filing-date column at all
(`pit_mode=True` is required to add `filing_date`/`form_type`), and even then
only the date.

## Cutoff diff (the decision-relevant axis)

At a cutoff one second before each accession's acceptance timestamp, ours
excludes the vintage (`first_available_at` = acceptance). EdgarTools has no
acceptance time to compare against: any date-level filter
(`filed_by = cutoff.date()`, its PIT mode granularity) admits the fact as
soon as the filing *date* arrives — **10.0–13.1 hours early** on these 16 rows
(bounded by 24h in general), i.e. a same-day lookahead window for any
intraday/decision-time use. This is an endpoint+model property (companyfacts
`filed` is date-only), not fixable by EdgarTools configuration; closing it
requires exactly the submissions acceptance join our collectors already do.

## Filings leg — field diff (our 12 pinned filings)

EdgarTools' submissions parser (`parse_entity_submissions`, recent window
1,000 rows parsed offline) **does** carry `acceptanceDateTime` in 6.8.0, and
agrees with ours on every checked field for all 12 pinned accessions:
form 12/12, reportDate 12/12, primaryDocument 12/12 (e.g. latest
`0000320193-26-000026`, 10-K, report 2026-09-26, accepted
2026-11-03T13:05:15Z, `aapl-20260926.htm`), acceptance timestamp 12/12,
0 acceptance fallbacks either side. Full rows in the JSON evidence
(`filings_diff`). So the filing-header leg of EdgarTools is sound; the gap
is specifically its *facts* model.

## Resource cost (measured, this machine)

| | Ours (stdlib collectors) | EdgarTools 6.8.0 sidecar |
|---|---|---|
| Install footprint | 0 (stdlib only, in main lock) | 36 distributions, **376 MB** venv |
| Wire bytes for this slice | 20,242 B concept + 163,474 B submissions | 3,859,360 B companyfacts (re-serialized; all concepts) |
| Import/runtime deps | `urllib`/`json`/`hashlib` | pandas, pyarrow, numpy, httpx stack |

## Verdict

**Keep the direct SEC path authoritative; do not adopt EdgarTools as a facts
source.** On values the tools agree perfectly (16/16 facts, 12/12 filings —
EdgarTools is a competent parser), but for AdvisorAI's PIT contract it is
strictly weaker where it matters: (1) no acceptance timestamp in the facts
model → up to ~24 h (measured 10–13 h) premature availability at any
date-granular cutoff; (2) `frame` dropped (endpoint property); (3) no
raw-byte provenance (dict-returning download, re-serialization hash only);
(4) ~190× wire bytes and a 376 MB Beta-status dependency stack to replace
two stdlib collectors that already pin, join acceptance, and flag fallbacks.
The one leg worth remembering is filing headers: EdgarTools 6.8.0 preserves
`acceptanceDateTime` there and matched 12/12 — if a future need (e.g.
filing-body/XBRL-document parsing behind the existing collector port)
justifies re-evaluation, that leg, pinned to an exact version in an isolated
venv, is the candidate; the companyfacts leg is not. Revisit only on a
specific gap the direct path cannot fill (per roadmap: "EdgarTools … for
specific gaps"), not as a default.
