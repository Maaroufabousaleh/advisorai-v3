# Model lifecycle schedules & qualification — owner runbook

Status: **not running.** No lifecycle schedule is armed by this change,
by CI, or by importing the code. The weekly Prefect flow has been proven
once in local ephemeral test mode (see "Scheduled-exec proof" below);
production cadence starts only when the owner explicitly arms it.

## Schedules (specs only, until armed)

Defined in `src/advisorai/orchestration/lifecycle.py`
(`build_lifecycle_schedules()` / `build_serve_specs()`):

| Key      | Flow                              | Cron (UTC)   | Effect |
|----------|-----------------------------------|--------------|--------|
| `daily`  | `model_catalogue_daily_refresh`   | `0 7 * * *`  | Catalogue snapshot/diff/summary refresh (artefacts only) |
| `weekly` | `model_lifecycle_weekly`          | `0 9 * * 1`  | Weekly report + per-task candidate screening (list-only) |
| `monthly`| `model_roster_monthly_reassessment` | `0 10 1 * *` | Planned-trigger stub only; no heavy runs |

None of these flows promotes a model, swaps a route, benchmarks, or
spends. Screening is per task profile (`extraction`, `short-reasoning`,
`coding`, `long-context`, `typed-decision`); the historical universal
32K-context bar now applies only to the explicit `long-context` profile.

## Owner: arm the schedules (explicit, blocking)

```bash
# from the repo root, with the project venv active
python scripts/serve_model_lifecycle.py --dry-run          # prints specs, arms nothing
python scripts/serve_model_lifecycle.py --flow weekly      # blocks; serves the weekly deployment
python scripts/serve_model_lifecycle.py --flow daily       # separate process, if wanted
python scripts/serve_model_lifecycle.py --flow monthly     # separate process, if wanted
```

Run one blocking process per flow you want armed, under whatever
supervision the host uses. Until you run one of these, nothing is
scheduled — that is intentional.

The weekly/daily flow bodies require a saved catalogue payload
(`catalogue_file`); live fetching stays in the env-gated
`scripts/run_model_lifecycle.py --live` and is never triggered silently
by a schedule.

## Scheduled-exec proof (test mode, already exercised)

`advisorai.orchestration.lifecycle.test_run_weekly_lifecycle(...)` runs
the weekly flow once against Prefect's local ephemeral test harness and
returns `report_artifact_exists`. The offline test
`tests/contracts/test_lifecycle_v2.py::test_weekly_flow_test_run_produces_report_artifact`
asserts the weekly report artefact exists after that test run. This
proves the flow executes and writes its report; it does **not** mean a
schedule is armed or has ever fired in production.

## Qualify a candidate model (env-gated, bounded)

```bash
export ADVISORAI_RUN_MODEL_QUALIFICATION_LIVE=1
python scripts/qualify_candidate.py \
  --candidate <model-id> --incumbent <model-id> \
  --profile extraction \
  --budget 6 \
  --incumbent-baseline artifacts/model-catalogue/scorecard.json \
  --live
# add --shadow to record candidate outputs alongside incumbent
# responses as evidence only (candidate output is never served)
```

- Default budget is 6 calls; the hard cap is 12 (the script and the
  library both refuse larger budgets before any call).
- Every response must prove $0 (`billed_cost_usd`/`estimated_cost_usd`
  equal to 0); a priced or cost-unverified response aborts the run.
- Checks are deterministic: required substrings, JSON schema keys where
  required, and latency budget, against versioned fixtures
  (`qual-fixtures.v1`, or `--fixtures-file` for a versioned JSON set).
- Outputs land in `artifacts/model-qualification/` by default: a JSON
  candidate report and a markdown proposal (promote / reject /
  more-data) with the scorecard vs the incumbent baseline and the
  rollback config diff text.
- **No auto-promotion:** the proposal changes nothing. Promoting a
  candidate is a reviewed config change by the owner; rollback is the
  inverse diff printed in the proposal.
