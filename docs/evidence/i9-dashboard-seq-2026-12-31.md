# I9 dashboard acceptance sequence — 2026-12-31

Roadmap gap **I9-DASHSEQ** (rank 13 in the roadmap gaps inventory):
run the [dashboard acceptance sequence](../plans/secure-operator-dashboard.md#delivery-and-acceptance)
against real I9 smoke artifacts and record per-screen PASS/FAIL with
artifact links. This is **not** a venue, paper-admission, or performance
claim. Real venue profiles remain I8.

**Honest scope.** All artifacts came from existing I9 smoke runs on this
machine, both fixture/simulator-labeled:

- `scripts/run_i9_e2e.py` (base `78b088c`): stage labels
  `sec=SYNTHETIC_FIXTURE_THROUGH_SAME_LOADER`, `btc_bars=FIXTURE`,
  `council_model=function_model_local_deterministic`,
  `hermes_gate=PHASE8_LOCAL_TEST_FIXTURE`; accepted scenario label
  `SYNTHETIC_ACCEPTED_CANDIDATE_SCENARIO_NOT_MARKET_DATA`.
- `tests/native_delivery/test_i9_stage5_virtual_session.py`: virtual-clock
  session on the deterministic local fixture lane, local simulated venue.

No credentials, no external network, loopback API only, no live venue.
Machine-readable detail (endpoint summaries, checks, artifact hashes):
[`i9-dashboard-seq-2026-12-31.json`](i9-dashboard-seq-2026-12-31.json).

## Per-screen verdicts (primary leg: `i9-stage5-traces`)

The primary leg ran the dashboard API against
`stage5-traces.sqlite3` (stage-5 session ledger + trace store), the I9 e2e
`research.sqlite3`, and the I9 e2e `sec_fixture` snapshot directory.

| Screen | Verdict | Artifact-backed evidence served | Exact gap / blocker |
| --- | --- | --- | --- |
| Portfolio / P&L | **FAIL** | Ledger-backed overview (`api_state=ledger-backed`, `synthetic=false`) served BTC position qty 1, mark 50000, notional 50000.00000000 from `ACCOUNT.fill_applied`, matching the ledger. Accepted-scenario leg served BTC-USDT qty 817.3644, mark 111, notional 90727.44840000 matching `fill_applied`. In the primary leg only, `/api/v1/performance` served the ledger scorecard slice (`total_utility=95`, `total_cost=5`), matching the single `paper_scorecard_recorded` event in the stage-5 ledger; legs 2/3 have no scorecard events and return `[]`. | `metrics.pnl = "not calculated"`, `equity_curve=[]`; no cash, fees, or benchmark projection in `build_ledger_overview`. Checklist item 1 incomplete. |
| Execution | **FAIL** | `/api/v1/paper/orders` and `/api/v1/paper/fills` match ledger events exactly: stage5 order `c6664c6c-...`, fill `4349cb92-...` qty 1 price 50000; accepted scenario order `225b5e12-...`, fill `afaa83f6-...` qty 817.36440000 price 111.00 (matches manifest `contract_fill_ids` and reconciliation `reconciled=true`, zero discrepancies). `/api/v1/traceability` links mission `2b1ba263-...` → proposal stance long → risk `evaluated` → order/fill → `reconciled=true` → outcome `net_utility=95`. | `PaperFillView` does not expose ledger fee (5 / 90.7274484), slippage, venue acknowledgement or strategy version. `run_i9_e2e` ledgers have no `MISSION` decision chain, so traceability there is empty (honest empty, no fabricated rows). |
| Risk & limits | **FAIL** | Kill switch `armed`, reconciliation `clean`, audit chain attested (75 events across 5 populated namespaces in the stage-5 ledger: account 1, order 9, mission 62, model 1, venue 2), session lifecycle projected, emergency halt control present in UI. | In ledger-backed mode `overview.risk_limits` is empty (`build_ledger_overview` sets `risk_limits=()`); hard-limit utilization and drawdown are only in the demo fixture. `source-health` is empty without `ADVISORAI_PHASE3_HEALTH_SNAPSHOT`; no stale/disconnect state projected. |
| News & Events | **FAIL** | None. | No News workspace in `dashboard/src/App.tsx` navigation and no API route; `/api/v1/news`, `/api/v1/news/headlines`, `/api/v1/dashboard/news` all return 404. |
| Research & Models drill-down | **FAIL** | `/api/v1/research/records` served 8 real registry records (2 each hypothesis/factor/experiment/validation); `/api/v1/research/lineage/{artifact_id}` returned the 4 linked records for ffd9857c-... (experiment/validation real I9 e2e ids with SEC/council/DSL hashes in metrics). | No Chronos/TimesFM checkpoint run, uncertainty, or primary document is linked in this registry; no abstention record is present in this artifact pair. Checklist item 3 incomplete. |
| Markets & OpenBB | **FAIL** | None. | No Markets & OpenBB workspace or API route; `/api/v1/markets`, `/api/v1/markets/search`, `/api/v1/openbb`, `/api/v1/openbb/quote`, `/api/v1/dashboard/markets`, `/api/v1/dashboard/openbb` all 404. I5 OpenBB qualification not wired to the dashboard. |
| SEC PIT operator view (#449) | **FAIL** | `GET /api/v1/dashboard/sec-facts` exists and is wired to `ADVISORAI_SEC_FACTS_SNAPSHOT_DIR`. | With the I9 e2e synthetic SEC fixture it returns **503** `SEC facts snapshot failed integrity verification`; direct projection raises `SnapshotIntegrityError: 'cik'` because the minimal I9 fixture manifest lacks producer fields (`cik`, `source_url`). No real out-of-tree SEC company-facts snapshot exists on this machine (searched `/mnt/c/projects`, `/home/maaro`, `/tmp`). The real #449 AAPL render remains unverified here. |
| Session traces | **PASS** | `/api/v1/dashboard/session-traces` served 9 traces from the real `TraceStore` (8 `session_checkpoint` + 1 `session_ended` outcome `clean`), cycle cutoffs 2026-12-11T00:00Z…T+7h, and all 8 trace checkpoint hashes match the ledger `session_checkpoint` hashes. With no trace store configured (legs 2/3) the endpoint returns `[]` — no synthetic rows. | The traced session is the synthetic virtual-clock rehearsal, not a real-duration owner session. |
| Operator / security / UI build | **PASS** (with gaps) | Security headers present on `/api/v1/health` (CSP `default-src 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`); auth status reports dev mode; `npm run build` succeeded (tsc -b + vite, 1579 modules, 20.94 s); served `dist` over loopback: `index.html` 200/1224 B, `assets/index-BT4BO2f0.js` 200/236876 B, `assets/index-Caf86Fa-.css` 200/39650 B; runner-asserted UI checks confirm dist present, both assets present, and no `ADVISORAI_*SECRET/TOKEN/PASSWORD/API_KEY` names in the built bundle. | Dev mode (`ADVISORAI_DASHBOARD_DEV_MODE=1`) skips password+TOTP; hotkey/keyboard-only flow, reconnect/stale UI states, and realistic-dataset latency budget were not exercised with a browser. |

## Acceptance checklist mapping

| Checklist item | Verdict | Met | Missing |
| --- | --- | --- | --- |
| 1. Portfolio and execution | **FAIL** | positions/marks/notional from ledger; fill IDs match ledger and reconciliation; accepted-scenario fill matches manifest; primary-leg performance slice matches ledger scorecard | P&L/cash/fees/benchmark; transfer-adjusted returns and reporting-currency conversion on known examples; stale mark, partial fill, mismatch scenarios; fees/slippage/venue ack in API |
| 2. Markets, OpenBB and news | **FAIL** | none | no screen/API for either; no qualified OpenBB result, duplicate/correction group, or options chain |
| 3. Research and model drill-down | **FAIL** | registry records + lineage drill-down; proposal/DSL/SEC hashes in metrics | Chronos/TimesFM checkpoint/uncertainty run, primary document, abstention→fill |
| 4. Operator acceptance | **FAIL** | security headers, auth mode, production build, static assets, no secret env names in bundle | protected password+TOTP path; hotkey and keyboard-only flow; persistent responsive halt control; trace links; latency/grid interaction budget; visible reconnect/stale states |

## Reproduce

```bash
# 1. I9 smoke artifacts (fixture/simulator-labeled; no network, CPU-only)
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  PYTHONPATH=src nice -n 15 /mnt/c/projects/advisorai-v3/.venv/bin/python \
  scripts/run_i9_e2e.py --work-dir /tmp/i9-dashseq-final/e2e

# 2. Stage-5 session + TraceStore artifacts (virtual clock, fixture lane)
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  PYTHONPATH=src nice -n 15 /mnt/c/projects/advisorai-v3/.venv/bin/python -m pytest \
  tests/native_delivery/test_i9_stage5_virtual_session.py -q \
  --basetemp=/tmp/i9-dashseq-final/stage5

# 3. Dashboard build and one acceptance leg (repeat for legs 2/3; see JSON commands)
(cd dashboard && npm run build)
PYTHONPATH=src nice -n 15 /mnt/c/projects/advisorai-v3/.venv/bin/python \
  scripts/run_i9_dashboard_acceptance.py --label i9-stage5-traces \
  --ledger /tmp/i9-dashseq-final/stage5/test_i9_stage5_virtual_session1/stage5-traces.sqlite3 \
  --research-registry /tmp/i9-dashseq-final/e2e/research.sqlite3 \
  --trace-store /tmp/i9-dashseq-final/stage5/test_i9_stage5_virtual_session1/traces.sqlite3 \
  --sec-snapshot /tmp/i9-dashseq-final/e2e/sec_fixture \
  --manifest /tmp/i9-dashseq-final/e2e/manifest.json \
  --ui-dist /tmp/i9-dashseq-final/dist --out /tmp/i9-dashseq-final/evidence-leg1.json
```

The runner starts `python -m advisorai.api.dashboard_server` on
`127.0.0.1:8787` with `ADVISORAI_DASHBOARD_DEV_MODE=1` and the supplied
`ADVISORAI_DASHBOARD_LEDGER_PATH`, `ADVISORAI_RESEARCH_REGISTRY_PATH`,
`ADVISORAI_TRACE_PATH`, `ADVISORAI_SEC_FACTS_SNAPSHOT_DIR`; it kills the API
process group after collecting evidence. Legs 2 and 3 used the I9 e2e
no-trade ledger and the labeled accepted-scenario ledger respectively; leg 2
served 0 fills for 1 risk-rejected order, leg 3 served 1 fill for 1 filled
order + 1 risk-rejected order (both matching their ledgers).

**Read-only input guard.** The runner refuses SQLite inputs (`--ledger`,
`--research-registry`, `--trace-store`) outside the system temp directory
unless `--allow-non-tmp` is passed: dashboard startup opens the ledger through
`SqliteLedgers` in WAL mode and can create `-shm`/`-wal` sidecars next to the
file. The guard was exercised with a path under `/mnt/c/projects/.../artifacts`
(exit code 2, no output file, dashboard never started) and all three legs were
re-run on fresh `/tmp/i9-dashseq-final/` copies of the ledgers, trace store,
registry, SEC fixture, manifest and `dist` (exit 0, identical verdicts and
identical SHA-256 hashes; all JSON entries record the copy paths). No non-temp
state was read or written. The evidence projection also maps any research
registry run token to `run_id` (deterministic hex suffix only); no raw run token
is written to the JSON or MD.

## Artifact hashes (local `/tmp`, not committed)

| Artifact | Path | SHA-256 |
| --- | --- | --- |
| I9 e2e manifest | `/tmp/i9-dashseq-final/e2e/manifest.json` | recorded in JSON |
| I9 e2e ledger (no-trade) | `/tmp/i9-dashseq-final/e2e/ledgers.sqlite3` | recorded in JSON |
| I9 accepted-scenario ledger | `/tmp/i9-dashseq-final/e2e/accepted-scenario/ledgers.sqlite3` | recorded in JSON |
| I9 research registry | `/tmp/i9-dashseq-final/e2e/research.sqlite3` | recorded in JSON |
| Stage-5 ledger (primary) | `/tmp/i9-dashseq-final/stage5/test_i9_stage5_virtual_session1/stage5-traces.sqlite3` | recorded in JSON |
| Stage-5 trace store (primary) | `/tmp/i9-dashseq-final/stage5/test_i9_stage5_virtual_session1/traces.sqlite3` | recorded in JSON |

## Remaining blockers (I9 test 7 not closed)

- News & Events and Markets & OpenBB workspaces/endpoints do not exist.
- Portfolio/P&L and Risk screens do not project authoritative P&L, cash,
  fees, benchmark, hard-limit utilization, drawdown, or stale/disconnect state
  from real ledgers (demo fixtures only).
- No real out-of-tree SEC company-facts snapshot on this machine; the I9
  fixture fails the #449 operator projection (missing `cik`/`source_url`).
- No Chronos/TimesFM checkpoint/uncertainty artifact or abstention→fill chain
  in this artifact set; session traces are virtual-clock, not real duration.
- Operator acceptance (protected auth, keyboard-only flow, latency budget,
  stale/reconnect UI) not exercised.

No roadmap board, PAPER-V1, or tracker row changes.
