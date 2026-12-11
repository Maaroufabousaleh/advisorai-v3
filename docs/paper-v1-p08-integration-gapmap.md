# PAPER-V1 P08 — integration gap map (prep only, row OPEN)

Status: **preparation only.** P08 acceptance needs the P06-approved
strategy on the reviewed integrated revision; P06 is open, so every row
below stays OPEN. This map records what `scripts/run_p08_prep_session.py`
plus the session suite already prove on the integrated stack, and what
evidence is still missing. Rehearsal only — never qualification evidence.

Harness: `scripts/run_p08_prep_session.py`
(`--route-cycles`, `--strategy-descriptor`, `--risk-reject-cycles`,
`--unapproved-attempts`, `--fault {stale,outage,ambiguous-ack,mismatch,estop}`).
Suite: `tests/session/test_p08_prep_script.py` (black-box, full stack),
`tests/session/test_strategy_approval_gate.py`,
`tests/session/test_integrated_fault_recovery.py`.

## What the harness proves today (integrated stack, fixture data)

- Pinned revision + config run: script pins `HEAD` + config hash, records
  session/run/cycle/decision/risk/order/reconciliation ids, asserts terminal
  stages, per-cycle reconcile, no duplicate order ids, clean stop + restart
  linkage, leases released. Tests: default + route mode in
  `test_p08_prep_script.py`.
- Strategy-descriptor shape (P06-candidate placeholder, NON-APPROVED):
  `--strategy-descriptor` accepts `adapter_name` + `model_id` (+ optional
  `score_window`/`formation_bars`); the harness stamps it
  `NON-APPROVED (P06 open; rehearsal only)`, folds it into the config hash,
  and uses its adapter name as the rehearsal-only route approval. A
  descriptor claiming approval is refused (fail-closed). Test:
  `test_prep_script_descriptor_stamped_non_approved`,
  `test_prep_script_descriptor_claiming_approval_refused`.
- Rejection exercised explicitly: `--risk-reject-cycles` routes LONG stance
  into a dust order limit so RiskKernel returns `risk_rejected` with
  traceable ids and a clean reconcile, venue untouched. Test:
  `test_prep_script_risk_reject_leg_rejects_explicitly`.
- Unapproved outputs blocked: `--unapproved-attempts` runs LONG stance with
  no approval and asserts `abstained` / `unapproved_strategy:<adapter>` with
  zero orders and a clean reconcile. Test:
  `test_prep_script_unapproved_attempts_abstain_fail_closed`. Unit depth in
  `test_strategy_approval_gate.py` (wrong-adapter, missing-proposal,
  rerun-prior cases).
- P09 faults on the integrated path (trigger → detection → recovery →
  clean close, per `--fault` record): stale (abstain
  `missing_closed_observation_data`, then route), outage (FAILED, orphan
  expired, no duplicate resubmission), ambiguous-ack
  (`reconciliation_failed`, blind resubmit refused, `reconcile_ambiguous`),
  mismatch (kill-switch trip on tampered venue cash, blocked cycle, owner
  resume), estop (halt → abstain → owner resume → route). Script tests cover
  stale/mismatch/estop end to end; `test_integrated_fault_recovery.py`
  covers all six (incl. restart + duplicate-cutoff) at session level.

## What is still missing (rows OPEN)

- P06-approved strategy: the rehearsal adapter is a placeholder. Needs the
  real approved adapter name + P06 qualification (forward window from
  2026-12-04, exclusive cutoff) wired as the route approval, on the
  reviewed integrated revision.
- Integrated (non-fixture) P09 evidence: the harness faults run against the
  in-memory paper venue with fixture snapshots. Acceptance needs the same
  fault demonstrations on the reviewed revision against the qualified
  venue path (Testnet order-handling per P02/P03), with owner-held
  evidence hashes.
- Campaign revision pin: P04 merge → P05/P06/P07 close on the merged base →
  reviewed P08 revision → accepted P09 evidence → pin the P10 campaign
  revision. None of that exists yet; do not relabel any rehearsal report
  as qualification evidence.
- Remaining script-level fault coverage: `outage` and `ambiguous-ack` are
  proven via the script smoke runs and `test_integrated_fault_recovery.py`
  but have no black-box script test yet (runtime budget); add them when
  touching this file next.

## Repro

- Full rehearsal:
  `python3 scripts/run_p08_prep_session.py --state-dir <out-of-tree> --cycles 1 --route-cycles 1 --risk-reject-cycles 1 --unapproved-attempts 1 --strategy-descriptor '{"adapter_name":"btc-tsmom-63d-longflat-v1","model_id":"btc-tsmom-63d-longflat-v1","score_window":"forward","formation_bars":63}' --fault estop`
- Suite: `pytest tests/session/test_p08_prep_script.py tests/session/test_strategy_approval_gate.py tests/session/test_integrated_fault_recovery.py`
