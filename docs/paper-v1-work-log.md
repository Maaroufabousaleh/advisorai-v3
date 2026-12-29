# PAPER-V1 integration work log

Integration lead record. One entry per meaningful change: decision + why,
commit/PR, reproduction, tests/CI, evidence + hashes, still unverified.
Credentials and raw private data never enter this log.

## 2026-11-17 — status check + P03 verification + dashboard blocker

### Status (verified from repo, not chat)

- `main` = `eb9cbcc` (#214). Local checkout was detached at `1e2138c`; all
  remote heads fetched before acting.
- #215 (`omp/research-to-paper-integration` → `main`, ready): head `7b05ce6`
  (Amendment 3). Python/lint/phase CI green; Dashboard build fails on npm
  audit; no independent review yet.
- #216 (`review/testnet-launch-path` → `main`, ready): head `b64d5c0`
  (tracker: P03 DONE). Same CI shape: green except Dashboard audit; no review.
- #220 (`omp/btc-shadow-accounting` → research branch, draft): head `e37f613`
  (Amendment 10, unchanged from last known). Same dashboard failure.
- #221 (docs draft) unrelated.

### Dashboard audit: external blocker, no supported fix (recorded once)

- Failure: `npm audit --audit-level=high` flags picomatch ReDoS
  GHSA-fc5q-39xc-vjpf (high) via `vite → tinyglobby → fdir → picomatch`.
- Reproduced locally from the committed lockfile. `dashboard/` has zero diff
  between `main` and every PR branch, so this fails `main` equally on its
  next run — not a branch regression.
- `npm audit fix` moves picomatch 4.0.5 → 4.0.7 but the advisory range is
  `<=4.0.7` and 4.0.7 is the newest published picomatch: still flagged.
  Latest `tinyglobby` still depends on `picomatch ^4.0.4`. No patched
  upstream release exists, so no semver-safe bump can clear the gate.
- Decision: leave the gate intact; do not retry version bumps, do not waive
  the check, do not widen PR scope with a vite major bump or fork override.
  Merge candidates stay merge-blocked on this check until upstream ships a
  fix or the owner directs an explicit, reviewed exception.
- Prior note agrees: `98896e3` already records this as the known `main`
  advisory with the gate left intact.

### P03 DONE: independently verified (no new venue writes)

- Claim (branch `review/testnet-launch-path`, commit `b64d5c0`): owner SELL
  FOK run `20261117T184837.169951Z` from `1e2138c`, genuine venue fill
  `BTCUSDT:2994757` (0.00009 BTC, zero USDT fee), exact reconciliation,
  clean restart, offline validator `p03_certified: true` (18/18).
- Reproduction (read-only, exact pinned commit, local checkout at `1e2138c`):
  `uv run python scripts/validate_binance_fill_evidence.py --evidence-dir
  artifacts/phase2/binance-spot-testnet/fill-probe/20261117T184837.169951Z`
- Result: exit 0, 18/18 checks pass, `fill_pass: true`,
  `p03_certified: true`, manifest SHA-256
  `535cfeba547fc469784b9cb46c09246967a9ff9479b499d507aaae381b718d5a`
  matches the tracker claim byte-for-byte (`sha256sum` agrees).
- Evidence preserved in place; nothing re-run or overwritten. No redundant
  owner order needed. P03 row can close on `main` once #216 lands.

## 2026-11-17 — P04 #215 verification at `7b05ce6` (prep complete, gates external)

### What was checked (isolated worktree `/tmp/r2p-review` at exact head)

- `tests/research/`: 189 passed with CI-identical env
  (`uv sync --locked --all-extras --group dev`). First attempt without
  `--all-extras` failed one lightgbm test — local-env artifact, not branch.
- Fixture replay (`--label lead-verify-7b05ce6`): SPY/TLT totals + all six
  window splits match the PR-stated numbers to the bp.
- Scope: 44 files, all research/tests/scripts/docs + one-line `.gitignore`
  (synthetic snapshot dir). No execution/risk/admission/gate/venue/
  credential/dependency/CI changes. New scripts use only public Binance
  HTTP (archive + klines); no secrets/POSTs/Testnet. `replay.py` one-liner
  (`int(Decimal(volume))`) numerically identical — exact repro proves it.
- History: 0 Yahoo refs in the 7 new commits; 0 added blobs >20KB.
- Path-scoping fixes (`5ca728f`/`f235045`/`d1a7d9a`): reviewed diffs +
  regressions; runner-owned root, payload root rejected, traversal/escape/
  symlink/non-file rejected pre-read. Bot threads addressed in code; UI
  resolution needs a reviewer with standing.
- Amendment-3 economics reviewed: signal at day-1 close from known closes,
  fill at next open, entry open→close + held close→close + exit
  prior-close→exit-open telescopes open-to-open; 20bps per unit change;
  BH = portfolio value minus one leg. No lookahead found.

### Flags (P06 reviewer, not P04 blockers)

- Strategy accrues additively (sum of daily simple bps) while BH is
  geometric (`last/first−1`). Toy always-long: gross 360.40 vs 365.85 on
  identical prices; gap compounds with trend/volatility — material to the
  181-day `net > BH` pass rule. Disclosed in-candidate (BH 46667.66 →
  137118.90 across amendments); P06 acceptance must rule.
- Real-snapshot plumbing totals + input hashes not independently
  reproduced (out-of-tree data); producing code paths are fixture-tested.

### Posted

- #215 comment `6964298616`: full verification (comment, not approval).
- #216 comment `6964300360`: P03 offline re-certification (18/18, exit 0,
  manifest `535cfeba…b718d5a` recomputed matching).

### Gates (both external — no further prep available)

- Independent approval on #215/#216: outstanding (owner + bot COMMENTED only).
- Dashboard build: upstream picomatch, no patched release; gate intact.
  Merge only after both clear; branch protections/review requirements kept.

## 2026-11-17 — P06 end-of-window fix (Amendment 11, `86a0d27`)

### Finding (verified absent at `e37f613`, not already fixed)

- `score_window` applied a traded day's fill without checking `fill_date <=
  mark`: a fill printing after the valuation mark changed the value at the
  earlier mark. Proven red: Mar 5 entry filling Mar 7 was applied at the
  Mar 6 mark.
- Benchmark entry (`first_open_after` past the first record) had no
  `entry_day <= mark` guard: flat-only Mar 4 scored at the Mar 4 mark
  priced the benchmark off the Mar 6 open. Proven red.
- Pending fills reported only as "missing", with no pending-until date.

### Fix (branch `omp/btc-shadow-accounting`, pushed `e37f613..86a0d27`)

- `src/advisorai/research/btc_scoring.py`: refuse fills printing after the
  mark; refuse benchmark entry after the mark; missing fills report
  `pending until <expected fill date>` when the decision record time shows
  the fill is not yet observable (data-loss case keeps the plain message).
  Window never moves. Docstring rules + Amendment 11 in the candidate doc.
- `tests/research/test_btc_scoring_rehearsal.py`: three fixture-only
  regressions, written red first, all green after.
- `tests/research/`: 216 passed (was 213), ruff check + format clean.
- No forward scoring, no orders, replay economics untouched. CI reruns on
  #220 (dashboard audit still red upstream — same external blocker).

### P06 scorer properties verified (offline, fixture-only)

- Fill-after-mark impossible (new guard); benchmark shares
  `first_open_after` timing with strategy fills (Amendment 9 +
  `test_execution_timing_matches_for_strategy_and_benchmark`).
- Pending fills pinned as above. Daily path rehearsed across restart
  (pre-outage bytes preserved), missed days (hold, excluded, never
  filled), duplicates (rerun appends nothing), late/uncompleted days.
- Preregistered window 2026-12-04..2027-06-02 (181 decisions), actual
  receipt/record times pinned per record, backdating impossible by
  append-only logs + recording cutoff.
- Forward shadow itself needs future market data (first signal 12-04):
  external time dependency, not runnable now. Dry-run workflow stays
  inert (schedule-only, contents:read, collection-only).

## 2026-11-17 — P07 bounded workflow (`744cb02` on `omp/btc-shadow-accounting`)

### Gaps found (proven before fixing)

- Retry duplicated experiments: `run_experiments` claimed "duplicates reuse
  stored experiments" but every retry stored new rows (random uuid4 +
  `created_at` in the content hash). Proven: same replay twice → 2
  experiment + 2 validation rows, different ids. The old dropped-step
  resume test passed while silently duplicating.
- Negative results were dropped: per-exposure failures (e.g. FIXC) lived
  only in memory + `rehearsal.json`; `prior_experiments` hardcoded
  `succeeded=True` for every stored record, so a rejection could never be
  retrieved as one.

### Fix (pushed `86a0d27..744cb02`, #220 reruns CI)

- `replay.py`: deterministic experiment identity (uuid5 over factor,
  policy, code/data/env hashes, costs, seeds, window requirement).
  `run_exposure` reuses the stored row: success rebuilds the exact
  `ExposureResult` from full-precision metrics (no recompute); recorded
  failures re-raise the original type+message. Metrics now full precision
  (+ per-window trades, window names, indexed regime triples) to make the
  rebuild exact. `run_replay` stores per-exposure failures as REJECTED
  experiments (get-or-create, stable ids in new `failed_ids`); unresolvable
  cost overrides key off raw values so they stay per-exposure failures
  instead of aborting the run. Nondeterministic success/failure flip trips
  a loud `RuntimeError` instead of overwriting.
- `workflow.py`: failure outcomes link to the stored REJECTED id (was the
  hypothesis id); `prior_experiments` reports stored status honestly with
  the failure string as detail.
- Rehearsal report adds `prior_succeeded`/`prior_rejected` +
  `experiment_rows`/`validation_rows`; plan doc records the guarantees.
- Tests: replay idempotency (equal results, stable rows, changed-costs
  freshness), failure persistence + reuse, partial-cost isolation,
  accepted/rejected retrieval, cancel→memory→resume. Resume test now
  asserts identical ids + stable rows (would fail on old code).
- `tests/research/`: 221 passed; ruff clean. Full suite: 9 failed / 1523
  passed — byte-identical failures on the clean base (phase0 isolated-
  runtime workstation-env issues, green on CI). Acceptance: 9/143 both
  sides, same cause. No regressions.

### Demo (real CLI, `/tmp/p07demo`, fixture only)

- First run: 2 accepted + 1 rejected (FIXC), 3 experiment / 2 validation rows.
- Rerun: identical ids, no new rows. Crash resume (dropped step): identical
  ids, no new rows, rejection preserved.
- Retrieval: `KEEP FIXA`, `KEEP FIXB`, `DROP FIXC: ValueError: ...no eligible
  month-end cutoffs...`, plus cancelled jobs as `unfinished` (tested).
- Cancellation takes effect at step boundaries (cooperative `cancelled()`
  + coordinator slots); mid-computation kill is out of scope by design,
  failed/interrupted jobs stay first-class memory.

## 2026-11-17 — P08/P09 offline fault paths (PR #222)

### Survey (before building)

- `main` already integrates supervisor + runtime + decision + RiskKernel +
  OMS + paper venue + reconciliation (`test_integrated_paper_session.py`,
  3 tests) with crash→recovery and evidence-gate abstention; OMS-level
  ambiguous-crash recovery exists (`test_strong_order_lifecycle.py`).
- Gap: no runtime-level fault tests for stale data, venue outage,
  ambiguous ack at the cycle level, mismatch trip → abstain, emergency
  halt, verifier-gated restart, or duplicate-run suppression.

### Built (branch `omp/paper-v1-p08p09-offline`, PR #222 → `main`)

- `tests/session/test_integrated_fault_recovery.py`: 7 deterministic
  offline tests, zero source changes. Stale cadence abstains (fresh
  routes); outage → FAILED + orphan expire/reconcile + clean next cycle;
  ambiguous ack → reconcile without resubmission (blind retry refused);
  tampered venue cash → durable kill trip + abstain until approved resume;
  halt → scheduler + routing stop, CLEAN end, approved resume;
  UNCLEAN restart → ABSTAIN without verifier, cancel + reconcile, verified
  restart → NORMAL, 2 distinct venue orders; same-cutoff rerun routes
  nothing new.
- Verified: 7/7 new, 143/143 session+execution+runtime, ruff check +
  format clean. Findings while writing (all handled in-test, no source
  changes): FAILED cycles carry no order ids (orphan found via OMS);
  stop/start order checks require an explicit venue verifier; restart
  without one yields ABSTAIN by design.
- PR #222 opened as ready-for-review; independent approval outstanding.
  Dashboard check will fail on the same upstream picomatch blocker.

### Not claimed

- P08/P09 acceptance needs integrated evidence on the reviewed release
  revision (approved strategy + merged base) — impossible before P04
  lands. This PR is offline prep only; integrated runs come later.

## 2026-11-17 — P10 campaign prep (preparation only, campaign BLOCKED)

- `docs/paper-v1-p10-campaign-prep.md`: entry criteria, session matrix,
  per-session evidence checklist, abort rules, no-compression rules,
  tracking convention, resume trigger. No sessions run — entry needs the
  reviewed P08 revision with P09 evidence accepted.
- Blocker chain: P04 merge → P05/P06/P07 close on merged base → P08
  integrated revision → P09 integrated evidence → campaign revision pin.
- Docs branch: `omp/paper-v1-docs` (work log + P10 prep), pushed, no PR
  yet — PR once the next checkpoint lands or on owner request.

## 2026-11-18 — P06 hosted recording workflow prepared + rehearsed (live NOT enabled)

- Branch `omp/btc-shadow-accounting` (#220 line), commits `3cb4011`
  (record workflow + script + 5 tests), `bcea270` (push-triggered
  rehearsal path), `3d4fbf9` (run-2 trigger). #215/#216 untouched.
- `.github/workflows/btc-shadow-record.yml`: rehearsal mode (fixture,
  any branch) + live mode (qualified snapshot + forward + recording).
  Live is triple-gated — default branch AND `SHADOW_LIVE_ARMED==true`
  repo variable AND script `--allow-live` + env — and unreachable now.
  No scoring in either mode; artifacts retained 365d.
- Why push-triggered: `workflow_dispatch` 404s for workflows not yet
  registered on the default branch (proven 3x), and this file cannot
  reach main before #215 (script imports `btc_shadow_job`). Pushes
  touching `.github/shadow-rehearsal.json` run the identical rehearsal
  job with dates/stamp/prior from the file. Schedule/dispatch paths
  remain for post-merge use.
- Hosted rehearsal (ubuntu-latest, persistent artifacts):
  - Run 1 (#44213457255): 2024-03-05 fresh chain, success; decisions +
    state byte-identical to the local run; forward hash `88a3eacb…f42f5`.
  - Missed run: no dispatch for 03-06. Run 2 (#44213609731, pinned
    prior 44213457255): 03-06 quarantined/missed, 03-07 scored long,
    03-05 fill observed at 209.0 (matches offline economics),
    `prior_report_sha256` linked.
  - Restart: `gh run rerun 44213609731` → byte-identical decisions,
    fills, state, report.
- Offline: 226/226 `tests/research/` green; ruff clean. New tests pin
  the two-run chain, missed day, idempotent rerun, tampered-prior
  refusal, and live-mode refusal without flag+arm.
- **Activation (owner step, NOT done):** after this file is merged to
  the default branch and P04 has landed, set repo variable
  `SHADOW_LIVE_ARMED=true` (`gh variable set SHADOW_LIVE_ARMED -b true`
  or web UI Settings → Variables). The next 01:30 UTC schedule then
  records live. Until then every live trigger fails loudly at the gate.

## 2026-11-18 — Independent AI review of #215/#216 (both APPROVE, merges BLOCKED on CI)

- Owner accepted independent AI review (fresh reviewer sessions, not
  the implementers) in place of human review. Heads confirmed unchanged
  at review time: #215 `7b05ce6`, #216 `b64d5c0`.
- #215 verdict APPROVE: 189 tests; fixture/replay values exact;
  multi-asset scope with venue boundaries; both code-scanning findings
  addressed in live paths with regression tests. Full record:
  PR #215 comment 6965903294.
- #216 verdict APPROVE: P03 DONE re-certified from existing artifacts
  only (no reruns/orders) — manifest hash, validator exit 0 18/18,
  ledger fill chain all match. Full record: PR #216 comment 6965905394.
- Verdicts also recorded in the tracker on this branch (seeded from
  `b64d5c0`, the newest tracker state; rows unchanged).
- **Merge decision: NOT merged.** `main` has no branch protection, so
  no eligible-account approval is required — but both PRs fail the
  Dashboard build check (upstream picomatch advisory, no patched
  release), and the merge instruction requires green CI without
  waiving the audit. Sole blocker: red Dashboard check. Verdicts lapse
  if either head moves (recheck then).

## 2026-11-18 — #215 + #216 MERGED per owner override (green CI excepted)

- Owner ordered the merge without green CI. #216 (`b64d5c0`) merged as
  `f5d053b`, #215 (`7b05ce6`) as `536c517` (local merge into a `main`
  worktree, pushed; reviewed heads byte-identical ancestors, AI verdicts
  stand). Only conflict: `.gitignore` (both append) → union in the merge
  commit. Merged tree re-verified: 189/189 `tests/research/` with the
  reviewer's extras env (plain env skips/fails lightgbm tests —
  environmental, also true on the reviewed head).
- Docs note: tracker on `main` at `d8b5a5d` — Merge-note section (verdict
  summary, override, Dashboard exception, re-audit trigger), P04 row
  DONE-with-override, count 3/10, P04-MERGED evidence bullet. P05 stays
  OPEN pending re-verification of its accepted evidence on `536c517`.
- The tracker copy seeded on this docs branch is SUPERSEDED by `main`;
  `main` is canonical from here on. PR comments posted on both PRs.
- Next runnable: P05 closeout verification on the merged base.

## 2026-11-18 — P05 DONE on merged base (`f499709`)

- Re-verified the owner-accepted BTCUSDT handoff on `d8b5a5d`:
  `test_btc_spot.py` 8/8 (PIT/completion/freshness/gap/provenance/
  fail-closed), `test_skills.py` + `test_multi_asset_replay.py` +
  `test_synthetic.py` green (31 total with btc_spot), pins intact
  (`1ee07b5b…53dce` in both plan docs, synthetic seed/SHA/counts in
  code), model id pinned in the candidate doc. Per-cutoff LightGBM
  stays private challenger research (not release-selected).
- The handoff doc's "(merge + green CI)" gate: satisfied by the merge
  plus the same owner Dashboard exception (recorded, not hidden).
- Tracker on `main` at `f499709`: P05 DONE, count 4/10. P06/P07 now
  unblocked on dependencies (need forward data / #220 landing).

## 2026-11-18 — #220 line merged with new `main`, retargeted to `main`

- Merged `main@f499709` into `omp/btc-shadow-accounting` as `6307f68`
  (clean, no conflicts); 226/226 `tests/research/` green on the merged
  tree. Pushed; PR base retargeted to `main` via the pulls API (`gh pr
  edit --base` exits 1 with a swallowed error on this repo).
- #220 diff vs `main` is now exactly Amendments 4–11 + the recording
  workflow. Still draft; forward data gates P06, review gates the merge.

## 2026-11-18 — #220 + #221 + #222 MERGED (AI-reviewed, Dashboard excepted)

- Owner ordered all three merged correctly. Landings first: #221
  (`ee79d74` docs-only, stale vs new `main`) merged `main@f499709`
  cleanly → `8b6b173`; #222 merged `main` → `58d1152` (7/7 new tests +
  301 session/execution/runtime green, ruff clean).
- Fresh AI reviews, all APPROVE, no findings: #220@`6307f68` (226
  tests, Amendment-4 economics, live-gate refusal, no scoring);
  #221@`8b6b173` (9 md files, claims verified); #222@`58d1152` (7
  hermetic fault tests, real assertions). Verdicts posted on each PR.
- Merged via `gh pr merge --merge` in order #221 → #222 → #220:
  `ee98795`, `efaa89d`, `c12e41c` (#220 marked ready first — `gh pr
  ready` works; only `gh pr edit --base` is broken on this repo).
  Reviewed heads verified ancestors; all other CI green, Dashboard red
  under the same owner exception.
- Tracker Merge note 2 on `main` at `3847694`. No row flips: P06 needs
  12-04 forward data; P07 needs a criteria check on the merged base;
  P08/P09 need integrated evidence. Count stays 4/10.
- Live schedules now registered on `main` (dry-run collection-only by
  design; record-live triple-gated, UNARMED).

## 2026-11-18 — P07 DONE on merged base (`81db5f4`)

- Live re-verification on `main@3847694` (`/tmp/p07main`, fixture only):
  run 1 → 2 accepted + 1 rejected (FIXC), 3 exp / 2 val rows; rerun
  identical ids, stable rows; crash resume (dropped `experiments` step)
  identical with rejection preserved; retrieval `KEEP FIXA/FIXB`,
  `DROP FIXC: ValueError: …no eligible month-end cutoffs…`.
- Tests 17/17 on `3847694` (`test_p07_rehearsal/session/registry_dsl`,
  incl. cancel→memory→resume). Isolation: zero secret/order refs in
  workflow/jobs; `var/advisorai` exclusion enforced
  (`run_research_workflow.py:79-83`); separate research SQLite files.
- Hermes RECORDED DEFERRED for PAPER-V1 (tracker bullet): Hermes path
  refuses without an admitted Phase 8 gate; no admission exists; the
  verified worker path never invokes it.
- Tracker on `main` at `81db5f4`: P07 DONE, count 5/10.

## 2026-11-18 — P08 prep: pinned revision + rehearsal session (row OPEN)

- Script `scripts/run_p08_prep_session.py` (this PR): real integrated
  stack (supervisor + runtime + reference model + RiskKernel + OMS +
  paper venue + reconciliation), 3 cycles → clean stop → restart →
  3 cycles, P10-format `report.json`. Labeled rehearsal, never
  qualification: reference model is NOT an approved strategy (P06 open).
- Prep run on `main@81db5f4` (`/tmp/p08prep`): 6/6 abstained, every
  cycle reconciled, no duplicates, no open orders, clean end, leases
  released. Ledger `5c9dec18…bedab`, config `bb9672ad85b1c1b7`.
- LONG-stance probe: still abstains (service evidence gate, empty
  council) — routing/rejection stay proven by
  `test_integrated_fault_recovery.py` on this revision, not the script.
  No research→OMS wiring (one label string in `application.py` only).
- P08 pin (prep): revision `81db5f4` + config `bb9672ad85b1c1b7`.
  Row stays OPEN: acceptance needs the P06-approved strategy.
- This PR also lands the work log + P10 campaign prep on `main`
  (docs-branch tracker copy stays behind — `main` is canonical).
  Later log entries go directly to `main`.

## 2026-11-18 — #223 MERGED (P08 prep + docs on `main`)

- Fresh AI review APPROVE at `aeae651` (no findings; reviewer
  independently reproduced the prep run and the config hash). All CI
  green except Dashboard (excepted). Merged as `9d8b6a0`; reviewed head
  verified ancestor.
- Tracker P08 PREP bullet on `main` (this commit): prep pin + gap
  (P06 strategy approval + integrated P09 evidence). Row stays OPEN,
  count stays 5/10. `omp/paper-v1-docs` retired (frozen, preserved).

## 2026-11-20 — P08 strategy-approval gate (branch `omp/paper-v1-strategy-gate`, row OPEN)

- Product enforcement that unapproved research outputs cannot reach OMS:
  `DecisionProposal.adapter_name` provenance (populated from the authoring
  artifact in both `ReferenceDecisionAdapter` paths + the service fallback)
  plus an `approved_strategy_adapter` gate in `PaperRuntime.run_once`
  before RiskKernel/OMS. Fail-closed default: `None` approves nothing;
  a missing or mismatched proposal abstains as
  `unapproved_strategy:<observed>` with decision/snapshot ids recorded,
  zero orders, and no risk decision. The name is ledger-visible via the
  existing `proposal_recorded` events.
- Rehearsal scaffold (`session/application.py`) pins
  `approved_strategy_adapter="owner-paper-reference-v1"` explicitly,
  documented as rehearsal-only — NOT a strategy approval. A reviewed
  release must pin the P06-approved adapter name instead.
- Tests: new `tests/session/test_strategy_approval_gate.py` (5 tests:
  approved routes with traceable ids; unapproved abstains with zero
  orders and clean reconcile; `None` denies routing; missing proposal
  fails closed; blocked-cycle rerun returns the prior without orders).
  Updated the `test_paper_runtime` helper (proposal + pin), pinned the
  fault-recovery/e2e builders, and fixed the `test_proposal` negative
  constructions for the new required field.
- Verification on `34e53a5` + gate: new + proposal 9 passed;
  session/runtime/decision/api 262 passed, 1 skipped (one subprocess
  rollback `TimeoutExpired` under full-suite load; isolated rerun green
  in 95s); research/learning 233 passed; `ruff check` + `ruff format
  --check` clean on all touched files; `run_p08_prep_session.py` on
  the gated tree: 6/6 abstained, clean end, leases released.
- Row stays OPEN: acceptance still needs the P06-approved strategy
  (forward data from 2026-12-04) and integrated (non-fixture) P09
  fault evidence on the final revision. No tracker row change.

## 2026-11-20 — P08 prep route-rehearsal phase (same branch/PR #224)

- `run_p08_prep_session.py` gains `--route-cycles N` (default 0,
  abstain-only behavior unchanged): a third post-restart phase with
  LONG stance through the app's passing fixture council
  (`PaperOwnerApplication._council`, `RECOMMENDATION` mission) and
  `reference-v1` explicitly approved — rehearsal-only, NOT a strategy
  approval. Exercises `orders_routed` plus cancel → acknowledge →
  reconcile to a verified clean stop (`SessionStopChecks` against the
  live route runtime; default checks force UNCLEAN once any order
  exists). Builder parameterized (council/stance/mission/approval/
  risk limits); route phase uses supported `max_*_notional` limits
  (the abstain legs' `gross` name is never risk-evaluated).
- Debugging trail kept: TRADE mission runs only the initial roles
  (gate `source_families:1<2`), RECOMMENDATION runs the full waves;
  `unsupported_hard_limit:gross` named the exact limit-name contract.
- Verification: `--cycles 3 --route-cycles 2` → 6 abstained + 2
  orders_routed with risk decisions, every cycle reconciled, all OMS
  orders closed, clean end, leases released; default mode still 6
  abstained, clean. `ruff check` + `format --check` clean.
- Row stays OPEN (needs P06-approved strategy + integrated P09
  evidence). No tracker row change.

## 2026-11-20 — Owner-level stale-data abstention test (same branch/PR #224)

- New `tests/session/test_owner_stale_data_abstains.py`: the integrated
  owner stack (qualification scenario: passing council + LONG stance that
  would route) served a stale-flagged snapshot abstains every cycle as
  `data_quality:stale` with traceable ids, zero order ids, no risk
  decision; the ORDER namespace holds only empty `reconciliation_recorded`
  events, venue submissions stay 0, and the supervised session stops
  clean (code 0). Covers the P10 matrix's stale-source cell through the
  integrated app, not a bare runtime.
- Verification: 1 passed; `ruff check` + `format --check` clean.
  (Assertion drafted too strong first — empty ORDER namespace — and the
  run corrected it: per-cycle empty reconciliations are the expected
  evidence, not orders.)
- Rows stay OPEN. No tracker row change.

## 2026-11-20 — Prep-script regression test (same branch/PR #224)

- New `tests/session/test_p08_prep_script.py`: black-box runs of
  `run_p08_prep_session.py` in both modes (`--cycles 1` default and
  `+ --route-cycles 1`), asserting the P10-shaped report (abstain
  counts, route counts, reconciled flags, order ids, clean end,
  leases released). Locks the rehearsal the owner will run so script
  rot is caught by CI, not at rehearsal time.
- Verification: 2 passed in ~15s; `ruff check` + `format --check`
  clean. Rows stay OPEN. No tracker row change.

## 2026-12-10 — Autonomous integration checkpoint (draft PRs #230–#233)

- Base `072e7c7` (origin/main). Tracker unchanged: **6/10 DONE (P01–P05, P07),
  NOT READY.** No row flips; no merges performed by this session.
- P06 forward qualification (draft PR #231, commit `6a3b49a`): forward
  window 6/181 decisions, unscoreable; `SHADOW_LIVE_ARMED` unset and NOT
  armed by agents. New one-command offline scorer
  (`scripts/score_btc_forward.py`) fixture-proven; live view exits
  INCOMPLETE naming `record 2026-12-04`. Owner action (exact, in PR #231,
  as corrected by audit PR #236):
  after merge to `main`, `gh variable set SHADOW_LIVE_ARMED --body "true"`,
  then one-off live dispatch `dates=2026-12-04…2026-12-08` (Dec 9
  quarantine / Dec 10 schedule nuances per audit PR #236); earliest
  guaranteed verdict 2027-06-05. Dry-run schedule green daily; live
  record schedule fails daily at the arm gate (expected).
- P08/P09 integration prep (draft PR #232, commits `e4abe49` + lint fix
  `de4517b`): prep harness extended with `--strategy-descriptor`
  (NON-APPROVED-stamped), `--risk-reject-cycles`,
  `--unapproved-attempts`, `--fault {stale,outage,ambiguous-ack,mismatch,estop}`;
  shared-OMS hydration bug fixed. 10/10 black-box tests pass. Gap map:
  `docs/paper-v1-p08-integration-gapmap.md`. P08/P09 stay OPEN (need
  P06-approved strategy + integrated venue fault evidence). Pre-existing:
  `test_strategy_approval_gate.py` 6 failures identical on clean base
  (pydantic drift, untouched by #232).
- Portfolio optimization bakeoff (draft PRs #230 CVXPY `e184649`, #233
  skfolio `104565f`): both disabled-by-default, research-env only. CVXPY
  leg agrees with skfolio challenger (weights [0.48667, 0.51333] vs
  [0.48968, 0.51032]; utility gap 6.8e-8); both beat required benchmarks
  on the frozen fixture moments. RESEARCH ONLY; no admission sought.
- CI observed 2026-12-10: #230 and #231 fully green incl. Dashboard build;
  #232 lint green after `de4517b`; #233 pending at log time. Upstream
  picomatch still 4.0.7 (no patched release); audit gate not modified.
- Blockers unchanged: forward data accumulation (P06), owner strategy
  approval, picomatch upstream fix. No venue writes, no secrets loaded,
  no orders submitted by this session.
- Independent AI review (fresh reviewer session, comments on each PR):
  all four CHANGES REQUESTED — #230 P2 recheck failures ignored;
  #231 P1 scorer horizon rejected final-day T+2 fill; #232 P2 alternate
  approval claims preserved; #233 P2 fabricated solver status. Fixes
  pushed same session: #230 `09028ac`, #231 `db2f922`, #232 `e780716`,
  #233 `b212d17`, each with regression tests; re-review + CI rerun are
  the remaining step before any owner merge decision. No approvals
  given by agents; merges remain owner-ordered.
- Re-review at fixed heads (CI reruns green on all four): #230, #232,
  #233 APPROVE on first re-review; #231 needed one round-2 fix
  (drawdown horizon, `27c560f`) and then APPROVE. All verdicts are
  review comments only; no GitHub approvals or merges by agents.
  Merges of #230–#233 (+ this log PR) remain owner-ordered.

## 2026-12-10 — Waves 2–4 checkpoint (full roadmap, draft PRs #235–#244)

- PAPER-V1 unchanged: 6/10, NOT READY. P06 audit (#236): 181 decisions
  derived from preregistered Amendments 1–2; earliest guaranteed verdict
  corrected to **2027-06-05**; Dec 4–8 dispatch valid-missed, Dec 9
  quarantined, Dec 10 via schedule. PR #231 packet corrected accordingly.
- Picomatch (#235): advisory GHSA-fc5q-39xc-vjpf **withdrawn 2026-11-18**;
  latest release still 4.0.7, no patched version. Dashboard CI green via
  withdrawal; gate untouched; watch criteria in memo.
- I1 Nautilus (#238 @40f2a5c): real BacktestEngine 1.231.0 replay joined to
  RiskKernel/OMS identity map; APPROVE. I3 Prefect+Hamilton (#237
  @649007c): native retry recovery + PIT Hamilton graph; APPROVE.
- Defects (#239 @51165f0): strategy-gate failures = editable-install src
  shadowing (fixed via pytest pythonpath src-first); LightGBM test =
  missing optional-extra guard (fixed). APPROVE.
- I2 PydanticAI (#241 @883a64e): real agent-loop council, FunctionModel
  honestly labeled (live call pending credentials); APPROVE.
- I4 LightGBM fabric (#240): real inference vs baseline
  (`adds_marginal_value=false` recorded); provenance-label P2 fix +
  Chronos-2-small/TTM-R2 weights inference in progress on same branch.
- I7 Qlib (#242 @e4a71b9): real benchmark on frozen private snapshot,
  challenger **not promoted** (net +2063.63 vs buy-hold +8767.23 bps);
  pinned mlflow==3.18.1 install set re-proven clean.
- I5 SEC EDGAR (#243 @4ccfae0): real keyless PIT filing snapshot (AAPL,
  acceptance-timestamp semantics); reuse-identity P1 fixed.
- E-registry GitHub verification (#244 @cf05b09): digest-verified release
  assets in Scout, live smoke passed; APPROVE.
- Environment limit hit 2026-12-10: OpenCode Go 5h usage limit (reviewer
  models 402/429, resets ~4h). Fix re-reviews for #240/#242/#243 pending
  reset; coordinator spot-checked #242/#243 fixes (sound). CI green on
  all wave heads observed. No merges/approvals by agents.
- Wave 5: I1.5 lifecycle (#246 @12923f4, stacked on #238): kill-switch/
  stale variants zero-submission; restart recovers via canonical ledger
  (engine re-instantiated, honest); ETH fixture slice cash-exact.
  I5 company-facts (#245 @c8ae2c2): real AAPL us-gaap/Assets PIT snapshot
  (acceptance-joined, 16 facts). Both CI green; coordinator spot-checked.
- Wave 6: I6 Research Brain (#247 @e245efb): bounded Scout→hypothesis→
  DSL→replay→registry cycle, idempotent restart, accepted+rejected
  retrievable, no trading authority; Hermes still OPEN honestly. CI green.
- I4 follow-up (#240 @24dcb22): Chronos-2-small + TTM-R2 pinned weights
  (110 MB total) in shared HF cache; real Chronos2 inference MAE 107.43
  vs naive 107.83 bps (CPU); provenance P2 fixed. TTM forward pass pending.
- Pending: Prefect persistent-server recovery (I3 follow-up running);
  independent re-reviews #240/#242/#243/#245/#246/#247 blocked on
  provider 5h usage limit (resets ~2026-12-11T02:00Z approx).
- Wave 7: I3 persistent-server recovery (#248 @e9b85a5, stacked on #237):
  real Prefect server stop/restart, exactly-one artifact, RSS recorded.
  I3↔I5 qualified flow (#249 @7d2978c, stacked on #248): Hamilton features
  over real SEC PIT facts, hash fail-closed, leakage invariance;
  **I3 → PASS (INTEGRATION)** (not paper-admitted). CI green both.
- I4 TTM-R2 (#240 @7aafc0b): real forward pass MAE 153.16 vs naive
  107.83 bps — worse on the synthetic window, recorded honestly.
  CI green. Kronos/FinBERT slice in progress on same branch.
- Re-review backlog complete (fresh-session reviewers; reviewer-model
  route credit-blocked 402, task-route used — independence preserved):
  APPROVE #240 @4f2657b (Kronos loader/Chronos quarantine/provenance
  fixes), #242 @e4a71b9, #243 @d25629e (end-of-day fallback + bounded
  gzip), #245 @37f1ff0, #246 @12923f4, #247 @e245efb, #248 @e9b85a5,
  #249 @7972234 (combined persistent+SEC test; I3 PASS (INTEGRATION)).
  All wave heads CI green. Every draft PR #230–#249 now has CI green +
  independent APPROVE comment. Merges remain owner-ordered; suggested
  order in RESUME state. PAPER-V1 still 6/10 NOT READY; P06 verdict
  2027-06-05 pending owner arm.

## 2026-12-11 — Autonomous merge wave (#230–#257 merged)

- Owner expanded merge authority; all PRs #230–#257 merged to main after
  per-PR head/CI/reviewer verification. Stacked chains merged bottom-up
  (#238→#246, #237→#248→#249, #253→#255→#257). Roadmap-row conflicts
  union-resolved at integration (per-milestone rows preserved).
- New on main since checkpoint: Hermes builder (#250), quant-quality
  study + negative-results log (#251), credential-gap packets + size-
  blocked model benchmarks (#252), IBKR_PAPER scope/profile (#254),
  I9 e2e stages 1–3 (#253/#255/#257: SEC PIT → Hamilton → council →
  Hermes DSL → replay gate → optimizer → sizing → RiskKernel →
  Nautilus → reconciliation → registry; demo honestly no-trades on
  current data, DSL REJECTED retained), P06 arming packet + fresh-chain
  guard + window-end recording stop (#256).
- PAPER-V1 unchanged: **6/10 DONE (P01–P05, P07), NOT READY.** P06 stays
  OPEN; packet `docs/plans/p06-owner-arming-packet.md` is the exact
  owner arm procedure (fresh_start first dispatch only). Nothing armed
  by agents. I3 = PASS (INTEGRATION) on roadmap board (not a PAPER-V1 row).

## 2026-12-11 — Qlib requalification + I9 stages 3–4 (#259–#266)

- Qlib audit (#259): original 2-asset experiment reproduced bit-identically;
  arithmetic-vs-compounded mismatch CONFIRMED (corrected net +1841.30 vs
  SPY BH +8767.23 bps), optimistic close-t timing CONFIRMED, adjusted-mixing
  REFUTED, VWAP substitution immaterial, concentration/degeneracy CONFIRMED.
  Framework PASS (engineering spike) / strategy REJECTED separated (NR-03).
- Universe (#262): 105-ticker PIT-labeled dataset, price basis corrected
  (split-adj/dividend-unadj vs total-return kept separate); 0 delisted
  coverage — HIGH survivorship bias explicit (NR-04 data-route rejection).
- Corrected experiment (#263): preregistered Top20 weekly next-open —
  all strategies REJECTED at gate (momentum baseline strongest; NR-05).
  CVXPY-in-loop (#264): gate FAIL all legs (+378.64% vs eq +860.49%);
  rejected, NR-07. No promotion anywhere; 2023–2025 window remains VIEWED.
- RD-Agent (#260): DEFER — core loop needs credentialed LLM (1.6 GiB,
  version skew); credential-free evaluators matched manual loop (NR-06).
- OpenBB (#265): prior rejection was use-case-only (paper FRED-gap eval);
  framework INTEGRATES keyless (SEC identical to direct path), runtime
  DEFER with caveats recorded. TimesFM (#266): 1.32 GB + non-commercial
  license → blocked, quality inconclusive (NR-08).
- I9 stages 3–4 (#257/#261): production DSL→optimizer gate + cost-aware
  sizing joins; synthetic ACCEPTED path driven through Nautilus fills +
  simulated-interruption fault leg. PAPER-V1 still 6/10 NOT READY.

## 2026-12-11 — I9 stage 5, I6 isolation probes, dashboard traces (#268–#272)

- I9 stage 5 (#268): injectable session clock seam (real default); virtual
  8h session in ~16 s with reconcile every cycle; fault at T+3h halts
  unclean. Real-duration run still pending (operator procedure).
- I6 probes (#269): network/fs-write/credential-env denials demonstrated;
  real env-scrub leak found+fixed (scrublist derived from
  config/secrets.py SECRET_ENV_NAMES). ctypes native-write bypass kept as
  loud strict-xfail: Python-level guards cannot attest native containment.
- Host sandbox (#270, in flight): opt-in bubblewrap backend; review caught
  and fixed parent-pickle privilege inversion (JSON transport now) and
  require-not-floor downgrade. CI bind-mount fixes iterating.
- Dashboard traces (#271/#272): read-only session-traces endpoint + panel
  (honest empty state) and opt-in TraceStore writer from session cycles;
  default off, ledger remains authoritative. PAPER-V1 still 6/10 NOT READY.

## 2026-12-11 — Operational turn: owner packet, baselines, TimesFM, I2 smoke (#275–#280)

- Consolidated owner packet (#275): one shared ModelGateway serves
  PydanticAI/Hermes/RD-Agent/TradingAgents; existing keys SET by name
  (ADVISORAI_LLM_API_KEY, OPENROUTER_API_KEY) — no new accounts needed.
  BEA key compromised -> rotation mandatory; everything else $0/free-first.
- TimesFM3 measured (#277): MAE 110.61 bps vs naive 107.83 (same #240
  window) — worse than naive, REJECTED FOR PROMOTION (NR-09). 1.32 GB
  download-once into shared cache; NC license recorded, research scope.
- Simple baselines (#276): preregistered mom/reversal/lowvol on 2016-2022
  dev folds — ALL FAIL gate (best mom12-1 IC +0.0179 < 0.02, NR-10).
  2023-2025 untouched (consumed). Vendor adjclose same-day revisions found.
- I2 real-model smoke (#278/#280): 5 bounded attempts via configured
  route — adapter shape defects found+fixed (gateway TEXT mode #279);
  attempt 5 SUCCEEDED: one real specialist call ($0.00 free route,
  validated SpecialistOutput, finish_reason=stop). Council run next;
  attempts preserved verbatim in evidence doc.
- Host sandbox (#270) merged: bwrap backend, JSON transport. PAPER-V1
  still 6/10 NOT READY; P06 arm remains owner action (packet #275 §2).

## 2026-12-11 — Council partial + regime diagnostics (#282/#283)

- I2 council (#282): 2 bounded full-council executions, 1/4 specialists
  live-validated each (different roles), rest http_429 free-tier
  admission + one length-capped reasoning blank. Gate ABSTAIN honest.
  Code route proven end-to-end; full PASS awaits owner paid-route
  decision (packet #275 S1, <=$1-5 cap option). I2 IN PROGRESS.
- mom12-1 regime diagnostics (#283, exploratory): IC +0.0287 in SPY-up
  regimes vs -0.0107 down; costs not binding (drag 5.1% of gross);
  fold ICs unstable (-0.033..+0.066). No conditional gate claimed; any
  trend-gated variant needs fresh preregistration on untouched data.
- PAPER-V1 still 6/10 NOT READY. Remaining: owner-gated items only
  (P06 arm, paid LLM route, IBKR paper, I9 real-duration run).

## 2026-12-11 — Free-first wave: council PASS, Hermes/RD/TA trials, paper-code (#285-#298)

- Diagnosis (#285): account tier 1000 free/day confirmed (993 left at
  probe); 429 cause = per-model free-pool admission, not quota. Gateway
  Retry-After capped 60s / backoff <=8s defects found.
- Free-first gateway (#287/#290): zero-price-verified routing (fail-closed,
  no paid fallback path), 10/min bucket, breakers, uncapped Retry-After,
  60/180/490s backoff, dated-alias verification, blank/length rotation.
  L1 base model: meta/muse-ember-1.1:free (owner-designated).
- Qualification (#291): muse L1 passes extraction/JSON; super-vl L2
  fallback; all calls $0. Local embeddings (#286): BGE-small provider,
  RD-Agent loopback embedding path proven. Flake fix (#292): hermes
  memory budget now delta-from-baseline (inherited-RSS root cause).
- I2 COUNCIL PASS (#293): attempt 4, 4/4 live-validated, gate LONG,
  $0.00. Board I2 -> PASS (INTEGRATION) on aggregate record.
- Hermes (#294): real task via loopback proxy, $0, isolation asserted
  (network denial NOT attested under share-net). RD-Agent (#296):
  plumbing PASS $0, discovery ties manual at 65x wall -> DEFER stands.
  TradingAgents (#297): bare bull/bear, exactly 2 calls $0, 1 verifiable
  correction. Paper-code (#298): MOP2012 -> Hermes candidate -> dev-fold
  eval IC +0.0152 -> REJECTED persisted (NR-11); loop proven end-to-end.
- Policy (#288): AGENTS.md free-first default for all sessions.
- PAPER-V1 still 6/10 NOT READY. Remaining owner items: P06 arm, IBKR
  paper, I9 real-duration run, BEA rotation. Paid LLM route no longer
  blocks research (free tier proven); $8 balance untouched.

## 2026-12-11 — Autoresearch loop/campaign1 + gateway wave (#304–#315 merged)

- Merges (merge-commit SHAs): #304 autoresearch loop
  `b696dba7a88a9cf828032c645f9bbf1a892ac974`; #305 Gemini/Gemma probe
  `4ac5d95594ce57c0c26815c69cc37e3cc8aff0d0`; #306 L0-L6 tier router +
  Gemini adapter `6c4df84d5955a103e820e95ea7078045efd0729c`; #307 prompt
  cache `c50689ca10b728dce820e1c5cbbb06d3a2a470e4`; #308 GPU bench
  `834b79921818ce242c8d1416011717ec25b5e21b`; #309 OpenCode probe
  `ecdbe1e49e3714bc794e29a87a65702c110d5cec`; #310 arch-docs
  `ce7cca712eab1360272f1e131eb98bf21c49994f`; #311 lifecycle v1
  `42b7a1df9d85bc4991a800453d50bf90b9edc8ed`; #312 local endpoint
  `c317c8ad56f42aa4fd451933e6af4034dd4297d0`; #313 decision bench
  `fac09df0f656e50250e61d94282de7021bcfd87f`; #314 campaign 1
  `77af92db8485b9dbaf695f822035a2414028806c`; #315 roster inventory
  `759377fc1ac75c78fc502d3ffa03aed0d6da68d6` (origin/main head).
- Campaign 1 (#314, NR-2026-12-11-12): preregistered (`21658a0`), 9 trials,
  **0 keeps**, incumbent mom12_1 unchanged (re-evaluated IC 0.01785).
  Best evaluated T3 IC 0.01859 — discard (below adjusted floor + min-delta).
  6/9 generator-side crashes (2x dunder AST, 3x artifact-missing, 1x relay
  startup); loop calls 37 vs observed upstream 16; wall 1326s/1800s; $0.
  Valid-implementation rate 3/9. A/B/C comparison:
  `docs/plans/research-approach-comparison-2026-12-11.md` — B unproven vs
  A (#276, best IC 0.0179, 4/4 evaluated) on quality; B's value is
  automation throughput + failure accounting. RD-Agent (C) DEFERRED,
  no run; reopen evidence stated in comparison §4.
- Honest status labels: **free-first** implemented and live-proven on the
  free route (council PASS #293, $0) — unchanged. **Tier router (#306)**
  implemented, tested on fake transport only; Gemini adapter/tier quotas
  are **CONFIG-unverified** (no Gemini key present, #305: GOOGLE_API_KEY /
  GEMINI_API_KEY absent by name; catalogue/quota claims UNVERIFIED-live,
  free tier PUBLIC-only). **Lifecycle (#311) v1 report-only**: snapshot/
  diff/quarantine-overlay/report, weekly flow **not armed**, no route
  changes. **Local endpoint (#312)** implemented (35 TestClient tests,
  fake delegates) but **untested-live** — no real upstream call made;
  live smoke needs an owner-minted token. Prompt-cache (#307) opt-in,
  default off. Decision hybrid bench (#313): measured, 6 dispatched calls
  $0, recommendation hybrid (local default, remote gated second opinion).
- PAPER-V1 **unchanged: 6/10 NOT READY.** Gates/status unchanged by this
  wave. Owner-blocked items stand: **P06** forward dispatch pending owner
  arm (agent dispatch cannot be armed by agents); **IBKR** owner account;
  **BEA** key rotation (compromised, owner action).
- Next tasks: (1) campaign-2 generator-interface fix (validator-forbidden
  constructs in prompt, artifact-missing bounded retry in-trial, relay
  startup hardening) then new preregistration; (2) local-endpoint live
  smoke (owner token); (3) lifecycle weekly arming decision (owner);
  (4) OpenCode key owner action (#309: key absent, no authenticated probe);
  (5) Gemini key owner action (#305: add one named key, then re-probe).

## 2026-12-11 — ATT12 wave: lifecycle armed, campaign 2, Laya trial, MultiWindow/R3 correction, endpoint E2E + streaming (#318–#327 merged)

- Merges (merge-commit SHAs, verified via `gh` 2026-12-11): #318 Laya
  identification `a0e50a90e7ccfcf44c43d7f8ed58427b3b4bde38`; #319 lifecycle
  armed `a620f22a5960f3411c92051da1e4fe3e33f3e228`; #320 MultiWindow
  `59bd0da3abbdd519005ac8fe7e33178f3d89fd59`; #321 campaign 2
  `6c922719c4fe4db776afcb2e70a0d955d2d0847e`; #322 endpoint E2E
  `e0823adbcc5a871650ff1ca3acdea01159e2ffcf`; #323 Laya trial
  `f9642a1e1905ce731585dc1075ad4eb69c00e28d`; #324 provider packets
  `df2f5ccf6823a9ad0b015d9d627518847ff2e144`; #325 prompt eval
  `47f45a6c516b553b19ad4766f13f4aafe4c89991`; #326 buffered streaming
  `ce38732e6d91134279d31b1965053328475b245f`; #327 Hermes retest
  `d39b76fe9415e3b2bc888f8ea88d8fe86ac82f9c` (origin/main head at branch base).
- Lifecycle (#319): schedules active-spec only — `LifecycleSchedule` specs
  + owner-run `scripts/serve_model_lifecycle.py` (`flow.serve` per flow,
  `--dry-run` prints specs; nothing arms on import, no daemon in CI, not
  described as daemon-armed). First live weekly report run (one env-gated
  `GET /models`, no inference): 437 entries, 14 verified-free, 0
  added/removed, **no flips**, quarantine overlay empty; candidate
  screening list-only (no auto-benchmark/spend/promotion).
- Campaign 2 (#321, prereg `409e434`): 4/4 trials evaluated (valid-gen
  4/4 vs campaign-1 3/9 — #317 generator fixes held), 0 keeps, incumbent
  `mom12_1` unchanged (re-evaluated IC 0.01785). Best: short-term reversal
  trial 0, IC 0.02088 — **discard** (below keep legs). Standalone
  low-volatility untested (infra stop at trial-4 generation: relay UDS
  never published; taxonomy infra 1). Liquidity-conditioned momentum
  **untestable-by-interface**: `score(series, calendar, idx)` receives
  closes only; provider stores `volume.day.bin` but `BarsData`/sandbox
  never pass it — no closes proxy faked. Persistence 0→4 experiments,
  0 promotions (NR-2026-12-11-13). $0.
- Laya (#318 identified, #323 trial): upstream identified as Convai
  Innovations Laya (`convaiinnovations/laya-typed-decisions` @ `4d97aac`,
  Apache-2.0) — high-confidence match to the in-repo placeholder
  descriptors; hard `vegaml`→`transformers>=5.17` conflict with the pinned
  `<5.6` forces sidecar isolation, never in-process. Trial (#323):
  isolated loopback sidecar + `LayaSidecarAdapter` (discipline mirrored
  from remote adapter), **sidecar-only, not wired into any default
  profile**, `ReferenceDecisionAdapter` remains qualified default.
  24-packet bench: Laya schema-valid 14/18, label acc 7/18 (7/14 valid),
  gate-fail abstain 1.0 — verdict **more-data, leaning reject** (below
  FLAT baseline overall, long-biased 10 long/1 short/3 flat, checkpoint
  confidences uncalibrated). Not adopted.
- MultiWindow (#320) + **TTM-R3 correction to the #308/#315 record**:
  3 disjoint PIT windows × 3 seeds, h32/h64. #308's TTM-R3 failure is
  **PROVEN harness class error**: `TinyTimeMixerForPrediction` loaded a
  `decompose=true` checkpoint — 0/468 tensors matched, so randomly
  initialised weights (redrawn per load) were evaluated, explaining CPU
  non-finite intermittency. Correct class
  `TinyTimeMixerForDecomposedPrediction` loads 468/468, finite 9/9, but
  native h30 only and worse than TTM-R2-h30 in 3/3 windows. R3 therefore
  **remains rejected-as-measured, but the cause was the wrong-class load,
  not the model** — the #308/#315 rationale ("non-finite / ~10× naive
  model failure") is superseded by this correction (register + roster
  addenda below). Kronos-base > Kronos-small relatively (re-admission bar
  met: direction 2/3, path-rank 3/3, MAE 3/3 — reverses #308's
  single-sample ordering), **but neither beats naive-flat reliably**
  (base 3/9, small 1/9; direction ≈ chance) → **no champion admission**;
  if a Kronos challenger slot is kept it should be base, sample-averaged.
  Chronos-2-small and TTM-R2 retained.
- Endpoint (#322 + #326 + #327): live E2E PASS pieces in #322 (scoped
  auth, exact cache, quota, fallback, paid fail-closed, prompt passthrough,
  isolation, $0) but Hermes task leg failed then (stream=true typed 400,
  no shim-free path). #326 adds **buffered** SSE streaming (delegate
  completes first, then pre-rendered SSE; first byte after completion —
  not token-streaming; errors stay typed JSON pre-first-chunk).
  #327 live retest **PASS**: Hermes through endpoint with direct buffered
  SSE (no shim), round 1 schema-valid `write_file`, validator passed,
  2/4 dispatch-counted calls, $0. **Caveat**: confirmation call 2 hit a
  provider-side HTTP 400 (Meta via openrouter) surfaced as typed 502 —
  attributed provider/model-side, not endpoint streaming; clean 2-call
  #303 completion did not reproduce. Honest label: endpoint streaming is
  **implemented and live-proven as buffered SSE**, true token-streaming
  is **not** implemented.
- Prompt eval (#325): offline PromptCompiler bench on packet-shaped
  traffic (council dedup −19.9% est. tokens, autoresearch −47.9%, budget
  trim −85.1%; required-substring survival 100% asserted; token basis is
  `ceil(chars/4)` ESTIMATE, supersedes the filler-shaped −71.8% figure).
  Per-tool verdicts: LLMLingua-2 reject-protected/defer, RouteLLM defer,
  DSPy scoped-offline-trial candidate, Promptfoo dev-only trial candidate.
- Provider packets (#324): name-only preflight (`scripts/
  check_provider_credentials.py`, never prints values, never sources
  `secrets.env`). Google: optional key, registry-first steps. OpenCode:
  `OPENCODE_API_KEY` NOT registered today (fail-closed) — a registry PR
  (KNOWN_ENV_NAMES + narrow scope) must merge **before** storing the key;
  free chat is native-client-only (403 otherwise), Jev callability
  unproven, no opencode/jev adapter wired. Owner actions in the packet
  were not performed by the PR.
- Honest status labels: lifecycle schedules = **active-spec, owner-armed
  via script, live report run once** (not daemon); Laya = **sidecar
  implemented, trial measured, NOT wired/admitted**; endpoint streaming
  = **buffered, live-proven with provider-400 caveat** (not true
  streaming); Gemini/OpenCode keys = **CONFIG-only, owner actions open**.
- PAPER-V1 **unchanged: 6/10 NOT READY.** Owner blockers stand: P06
  forward arm, IBKR paper account, BEA key rotation.
- Next tasks: (1) campaign 3 preregistration — standalone low-volatility
  plus a **volume-interface extension** (pass `volume.day.bin` through
  `BarsData`/sandbox `score` signature) under its own review, since
  liquidity is untestable-by-interface today; (2) Laya retrial only if
  pursued with ±2e-4 probability-sum tolerance and larger packets
  (current verdict: more-data leaning reject); (3) endpoint
  true-streaming delegate only if ever needed (buffered SSE proven);
  (4) provider-key owner actions per #324 (Google optional key; OpenCode
  registry-first sequencing); (5) P06 / IBKR / BEA unchanged owner blockers.

## ATT13 wave (#329-#340) + laptop safety incident — 2026-12-28

Merges verified via gh: #329 `0953f20`, #330 `a1df639`, #331 `5923ec6`,
#332 `1fa4ed1`, #333 `fbf3cd9`, #334 `d05b3c0`, #335 `e870607`,
#336 `d7f99c1`, #338 `61a11b1`, #339 `51c3d1d`, #340 `d18d044`.
#337 (Kev/Laya round 2) still open: implementation pushed, bench
evidence rerun pending (see safety hold below); its only CI failure
is one I001 import-sort lint error.

Delivered: feature interface v2 (PIT-safe, backward compatible, #330);
relay UDS root-cause fixed — slow package import vs readiness window
(#332); OpenCode credential registry scope `OPENCODE_CONSOLE` (#329,
owner may now store `OPENCODE_API_KEY`); TTM decomposed-class loader
fix + fail-closed checkpoint tensor-match for TTM/Kronos/Chronos
(#335); gateway multi-turn tool-pairing preservation — root cause of
the #327 turn-2 failure was ours (stripped tool_calls/tool_call_id),
fixed + wire-proven (#333); lifecycle v2 per-task screening + bounded
qualification runner, no auto-promotion (#331); prompt A/B partial:
provider tokens -52% on super-vl pairs, muse cells unmeasured (#334);
gateway identity normalization hardened to selector-AND-actual with
selected-endpoint proof binding after coherent-tamper blocker (#339).

Campaign 3 (#338, prereg `c5cb770`): Arm A deterministic 6/6 evaluated,
0 keeps (best IC 0.01584); Arm B Hermes v2 8 trials, 0 evaluated —
relay healthy, upstream retired `meta/muse-ember-1.1:free` (HTTP 404),
$0 pin held. Evidence + NR-2026-12-13-14 recorded.

### Laptop safety incident (2026-12-28) — hold enforced

During ATT13 execution the laptop unexpectedly powered off again.
Matches the 2026-12-16 record (Kernel-Power 41 x3, GPU 100% +
concurrent CPU jobs, no thermal trace; cooling/power delivery
unchecked). Contributing operator error: the Kronos GPU bench was
relaunched on the pre-guard #340 branch (guard on main since the
incident fix) while several heavy agents ran concurrently, violating
`~/.config/advisorai/gpu-bench.disabled` and one-at-a-time rules.
All agents halted; GPU run aborted with partial output discarded.

Protocol until owner hardware check (cooling/power delivery) clears
the hold file: NO GPU benchmarks (guard refuses before CUDA init at
main and worker entries), CPU-only checks one at a time with
`OMP_NUM_THREADS=1`, no concurrent heavy agents. #340 merged as
BLOCKED evidence (`blocked_gpu_safety_hold`, rerun prerequisites
staged). Open after clear: #337 lint fix + Kev bench rerun
(CPU-serial), Kronos GPU rerun, lifecycle re-pin of a verified-free
replacement for the retired muse slug.

## ATT13 continuation under laptop safety protocol (#342-#349) — 2026-12-29

Merges verified via gh: #342 `7f178ef`, #343 `32bc524`, #344 `dbf58da`,
#345 `6f534fc`, #346 `a17d88a`, #347 `5c378de`, #348 `73654af`,
#349 `1cbbc51`. All work below ran CPU-only, serial, threads=1,
`nice -n 15`, GPU untouched (hold file present throughout).

- Free-route re-pin (#342): upstream retired `meta/muse-ember-1.1:free`
  (404). Live catalogue 437->462 entries, verified-free 14->15.
  Primary re-pinned to `nvidia/nemotron-3.5-super-vl:free` (verified $0,
  structured+tools); chain `(super-vl:free, liquid/lfm-3-1.7b:free)`;
  retired slug fails closed typed, never paid fallback. Live smoke
  1 call PASS $0.
- Relay defect (#343): loopback relay left 30s connect timeout on pump
  sockets, severing buffered-SSE responses idle >30s (the recurring
  "~70s super-vl hang"). Fixed: connect bounded, pump unbounded.
- Hermes 2-turn saga: budget raise to 8192 (reasoning exhaustion at
  1024, #344); adapter defect fixed — unadmitted TOOL_OPTIONAL demanded
  typed JSON for plain-text final answers (#345, schema-violating JSON
  still fails closed). Result (#346/#347): transport clean 2-turn BOTH
  legs (pairing live, exit 0); validator PASS on attempt r4 leg 2
  after stochastic single-field omissions (model-side). Clean multi-turn
  through canonical endpoint achieved.
- Council re-qualification (#348): super-vl 4/4 typed-validated
  first-try on frozen_packet, $0, no rotation failures (historical muse
  attempt needed 429 rotation). Recommendation: data_verifier/
  technical_flow/risk_opportunity council-qualified; skeptic more-data
  (dissent dropped, n=1). Runner pin flip NOT performed — pending
  owner-approved config decision.
- I5 expansion (#349): MSFT `us-gaap/Assets` PIT snapshot, 16 facts,
  16/16 acceptance-joined, 0 fallbacks, hash-pinned manifest. I5
  remains OPEN.
- Kev round 2 (#337, merged earlier): promote-none; Kev-0.8B strongest
  correctness (0.781) but latency bar missed under threads=1 safety
  caps; Laya tolerance repairs schema but short recall 0.

Still blocked: Kronos real-market GPU bench (hold file; #340 BLOCKED
evidence stands). Owner actions unchanged: P06 arming, IBKR paper,
BEA rotation, council pin-flip decision, cooling/power-delivery check.

## Council pin flip muse→super-vl — 2026-12-29

`scripts/run_i2_council.py`: `FREE_FIRST_PINNED_MODEL` flipped from the
retired `meta/muse-ember-1.1:free` (#342) to
`nvidia/nemotron-3.5-super-vl:free` per council re-qualification evidence
(`docs/evidence/council-requal-super-vl-2026-12-28.md`, #348: 4/4
typed-validated first-try, $0, no rotation). `FREE_FIRST_CHAIN` preserves
the prior explicit order minus the dead slug: super-vl → ultra → router.
All roles including `skeptic_base_rate` use this chain (no per-role
special case); skeptic dissent retention remains unproven/more-data
(#348). No live smoke for this flip — #348 live evidence suffices.

## ATT14 continuation (#351-#353) — 2026-12-29, safety protocol holds

Merges: #351 `4674c07` (campaign 4), #352 `8a49d64` (council pin-flip),
#353 `8fc2772` (I5 MSFT submissions). CPU-only serial throughout.

- Campaign 4 (#351): prereg `9719043`; Hermes v2 + super-vl generation
  via hardened relay. 9/10 trials, 8 evaluated, 0 keeps; best IC
  0.02508 (T7, fails adjusted floor/net/folds); incumbent mom12_1 holds.
  Generator sampled only liquidity (5) + low-vol (3) families.
  NR-2026-12-29-15. Super-vl replaces muse as viable generator.
- Council pin-flip (#352): runner primary now
  `nvidia/nemotron-3.5-super-vl:free` per #348 evidence; chain keeps
  ultra (TEXT-mode dispatch — structured flag irrelevant) per review.
  Skeptic dissent-retention still more-data.
- I5 (#353): MSFT submissions PIT chain, 12 filings, 16/16 joined
  (0 fallbacks), raw sha cross-identical with #349 facts pair. I5 OPEN.

Blocked unchanged: Kronos GPU bench (hold file; owner cooling/power
check). Owner-only: P06 arming, IBKR, BEA rotation.

## ATT15 continuation (#355-#356) — 2026-12-29, safety protocol holds

#355 `e88a3d5` Kronos-mini CPU: MAE 937.6 bps h21 vs naive 107.8 on
#240 window (3 seeds, checkpoint 80/80 fail-closed verified) — mini
stays challenger, far worse than small/base on this window.
#356 `2fa4dd9` deterministic v2-feature sweep: 13 frozen specs, all
discard (best rev5_volfilter IC 0.0162); incumbent mom12_1 (0.0178)
still best on dev set; rerun hash-identical. Exploratory-dev only.

Hermes clean 2-turn (#346/#347) and council pin-flip (#352) recorded
in ATT14 entry above. Next CPU-safe candidates queued: two-family
council lineage, lifecycle weekly refresh. GPU bench still blocked
by hold file pending owner cooling/power check.

## ATT16 continuation (#357-#359) — 2026-12-29, safety protocol holds

#357 `51a183e` ATT15 log. #358 `7e33eb7` two-family council lineage:
one frozen_packet served by super-vl x3 + lfm skeptic; gate/proposal
end-to-end (plumbing demonstrated), but lfm skeptic abstained with no
dissent retained — strictly worse than super-vl skeptic (#348); no pin
change, all-super-vl (#352) stands. #359 `ea1942d` lifecycle weekly:
462 entries/15 verified-free unchanged, 0 flips, quarantine empty;
super-vl+lfm chain intact.

Queued CPU-safe next: skeptic dissent-retention bounded run
(super-vl, packet variants). Campaign 5 deferred (deterministic sweep
#356 + campaign 4 #351 both negative on same families; gates unmet).
GPU bench still blocked by hold file pending owner cooling/power check.

## ATT17 continuation (#360-#365) — 2026-12-29, safety protocol holds

#360 `b58b827` ATT16 log. #361 `db05874` skeptic dissent FAIL (super-vl
0/2). #362 `35cc456` alt search: nano-omni 0/2, GLM/intellect
429-unavailable (not judged), de-prime insufficient. #363 `df179b5`
spawn parent-deadline fix (bootstrap allowance; child alarm stays
authoritative) — cleared CI flake class. #364 `8046182` deterministic
dissent fill (per-% clause-local resolution, subject/period grouping,
range skipping; model dissent never overwritten, provenance recorded).
#365 `4efda70` live proof: strengthened packet council — skeptic
abstain/empty pre-fill, post-fill 3 cited refs + unresolved=true,
clean control no-fill. Caveat: fill is packet-global (all roles) —
per-role relevance filtering is a queued refinement.

Still blocked: Kronos GPU bench (hold file). Deferred: Campaign 5
(deterministic sweep + C4 negative on same families). Owner-only:
P06 arming, IBKR, BEA rotation, cooling/power check.

## ATT18 continuation (#366-#368) — 2026-12-29, safety protocol holds

#366 `b58b827` ATT17 log (prior entry). #367 `73ca1d0` per-role dissent
fill gating (data_verifier any-metric; skeptic base-rate only;
technical/risk abstain-only; unknown fail-closed). #368 `04163df`
live proof on strengthened packet: verifier+skeptic filled with cited
refs, technical/risk support unfilled, graph disagreement 7 (was 13
packet-global). Deterministic dissent surfacing now live-proven.

Queued next: paper-to-code workflow demo (Hermes via endpoint).
Still blocked: Kronos GPU bench (hold file). Deferred: Campaign 5,
per-role abstain-fill live cell, GLM/intellect skeptic retry after
upstream quota reset.

## ATT19 continuation (#369-#370) — 2026-12-29, safety protocol holds

#370 `2bc08ac` paper-to-code endpoint demo (prior merges #366-#368 in ATT18 entry). Hermes via canonical
endpoint implemented vol-scaled short-term reversal from preregistered
spec (08:08:27Z, before first dispatch): clean 2-turn, sandbox fidelity
exact (36,448 pairs, 0 mismatches), evaluated IC +0.0065 vs incumbent
0.0178 → DISCARD by gates, REJECTED persisted. Full loop
literature→code→sandbox→eval→memory demonstrated with zero shipped
adapter changes and $0 spend (2/6 dispatches).

Deterministic dissent fill (#364) + per-role gating (#367) with live
proofs (#365/#368) stand. Skeptic model-side retention remains FAIL
across super-vl/nano/de-primed (#361/#362); GLM/intellect retry queued.
Campaign 5 deferred. Kronos GPU bench still blocked by hold file.

## ATT20 continuation (#371-#372) — 2026-12-29, safety protocol holds

#371 `c6b7cba` ATT19 log. #372 `f2336e0` GLM-5.3 skeptic retry:
unavailable (429 persists across both authorized legs; packet (b) not
attempted per stop rule) — native-retention question still unanswered,
deterministic fill (#364/#367, live #365/#368) remains the surfacing
mechanism. Phase-acceptance CI flake on first run (quiet-canary test,
docs-only diff); rerun green, noted for monitoring.

Next: Qlib corrected screening (bounded, informational-only). Still
blocked: Kronos GPU bench (hold file). Deferred: Campaign 5.
Owner-only: P06 arming, IBKR, BEA rotation, cooling/power check.

## ATT21 continuation (#373-#375) — 2026-12-29, safety protocol holds

#373 `d85e56a` ATT20 log (quiet-canary phase/full-suite flake on first
CI run, rerun green — second occurrence, monitoring). #374 Qlib
screen BLOCKED evidence + runner (pyqlib absent from lock;
incumbent reproduced 0.01785/+417.42%). #375 `17a534b` Qlib sidecar
screen executed (pyqlib 0.9.7 pinned sidecar, main lock untouched):
Alpha158+LightGBM IC 0.02154 (Δ+0.0037 vs incumbent) but net +354.61%
< incumbent +417.42% on turnover 220 vs 42 (5bps) — H1 narrow, H2
fails, informational-only, no promotion.

Next candidates (CPU-serial queue): turnover-aware Qlib variant as
preregistered Campaign-5 hypothesis source; quiet-canary flake
watch; weekly lifecycle refresh. Still blocked: Kronos GPU bench
(hold file `~/.config/advisorai/gpu-bench.disabled`). Owner-only:
P06 arming, IBKR paper acct, BEA rotation, cooling/power check.

## ATT22 continuation (#376-#377) — 2026-12-29, safety protocol holds

#376 `166b741` ATT21 log. #377 `638506e` Qlib sticky variant
(preregistered single rule, prereg commit precedes results): control
reproduces #375 exactly; sticky net +464.04% ≥ incumbent +417.42%
(net leg PASS) but turnover 170.85 vs ≤110.18 criterion FAIL and IC
0.02154 < 0.03 floor FAIL — preregistered primary NOT met,
informational-only. Net gain mostly selection effect, not cost
saving; no sweep/tuning license taken from this result.

Next: weekly lifecycle catalogue refresh. Still blocked: Kronos GPU
bench (hold file). Owner-only: P06 arming, IBKR, BEA rotation,
cooling/power check.

## ATT23 continuation (#378-#380) — 2026-12-29, safety protocol holds

#378 `5994899` ATT22 log. #379 `7ce1d37` lifecycle weekly refresh2:
462/15 unchanged, 0 flips, council chain intact, single GET zero
inference. #380 `6793609` quiet-canary de-flake: root cause measured
(~0.09s wall-clock margin; outcome due only at second hourly cycle),
deterministic virtual-clock seam (default real clock unchanged, zero
assertions altered) — flake class closed.

Next: I5 third-issuer SEC snapshot (AMZN Assets + submissions).
Still blocked: Kronos GPU bench (hold file). Owner-only: P06 arming,
IBKR, BEA rotation, cooling/power check.

## ATT24 continuation (#381-#382) — 2026-12-29, safety protocol holds

#381 `383cd9d` ATT23 log. #382 `471bf72` I5 AMZN snapshot: Assets
facts 16 (4×10-K/12×10-Q) + submissions 12 filings, cross-paired raw
identity, 0 acceptance fallbacks; AAPL/MSFT/AMZN PIT SEC coverage now
3 issuers. I5 remains OPEN (FRED/ALFRED key-blocked).

Remaining CPU-serial queue is thin by design: Campaign 5 only on a
genuinely new hypothesis source (sticky-Qlib net leg passed but
turnover/IC-floor legs failed — hypothesis-generating, not a tuning
license); GLM/intellect skeptic retry on quota reset; weekly
lifecycle rhythm. Kronos GPU bench blocked by owner hold file.
Owner-only: P06 arming, IBKR, BEA rotation, cooling/power check.

## ATT25 continuation (#383-#384) — 2026-12-29, safety protocol holds

#383 `6e743dc` ATT24 log. #384 `442ed96` intellect-4 skeptic retry:
429-persisted (2/4 dispatches, stop rule honored) — with GLM (#372)
and super-vl/nano (#361/#362), model-side skeptic dissent retention
is closed as unavailable/empty across all tried free candidates;
deterministic fill (#364/#367) is the surfacing mechanism.

Next: endpoint true-streaming investigation/implementation.
Still blocked: Kronos GPU bench (hold file). Owner-only: P06 arming,
IBKR, BEA rotation, cooling/power check.

## ATT26 continuation (#385-#386) — 2026-12-29, safety protocol holds

#385 `c5f9232` ATT25 log. #386 `809d674` endpoint streaming gap:
no streaming primitive at any layer (port complete-only, adapter
forces stream:False, transport whole-body) — endpoint-local streaming
rejected as fake (would bypass cache/fallback/cost/recording);
buffered semantics pinned by canary tests, ordered design recorded
in runbook. Phase-1 (port chunk type + transport line-yield +
adapter SSE parse, TEXT-first) queued next; endpoint wiring after.

Still blocked: Kronos GPU bench (hold file). Closed: skeptic
model-side dissent (fill mechanism). Owner-only: P06, IBKR, BEA,
cooling/power check.

## ATT27 continuation (#387-#388) — 2026-12-29, safety protocol holds

#387 `ce7966b` ATT26 log. #388 `842e728` streaming phase-1:
GatewayChunk port + TypedGatewayAdapter buffered default (real
subclass inheritance; Protocol default found unreachable by review
and fixed) + SafeHttpClient.stream_lines + adapter TEXT SSE parse,
fail-closed edges, complete() untouched; live 1 dispatch $0,
first chunk 967ms. Canary semantics for buffered delegates preserved.

Next: streaming phase-2 (policy pass-through + endpoint incremental
emission + first-token metric). Still blocked: Kronos GPU bench
(hold file). Owner-only: P06, IBKR, BEA, cooling/power check.

## ATT28 continuation (#389-#390) — 2026-12-29, safety protocol holds

#389 merge: ATT27 log. #390 `fc91db8` streaming phase-2: policy
pass-through (gates pre-dispatch, fallback only pre-first-chunk,
streamed cache bypass documented) + endpoint incremental emission
(peek-then-relay, mid-stream error no [DONE], disconnect records
once); buffered canary intact; live 14 chunks TTFT 2047ms < total
2583ms, $0. True streaming now live end-to-end at adapter+endpoint
layers.

Next: Hermes consumer E2E over streamed endpoint (≤2 calls).
Still blocked: Kronos GPU bench (hold file). Owner-only: P06, IBKR,
BEA, cooling/power check.

## ATT29 continuation (#391-#392) — 2026-12-29, safety protocol holds

#391 `7f67b39` ATT28 log. #392 `fc98cd5` Hermes streamed-endpoint
E2E: leg PASSED over buffered SSE (pairing intact, validator passed,
2/2 dispatches $0); true incremental unreachable for tool-bearing
turns — exact 3-link chain recorded (endpoint TEXT/no-tools guard,
harness wrapper hides stream_complete, adapter tool-delta assembly
deferred). No incremental claim made.

Next: streaming phase-3 tool-delta assembly. Still blocked: Kronos
GPU bench (hold file). Owner-only: P06, IBKR, BEA, cooling check.

## ATT30 continuation (#393-#394) — 2026-12-29, safety protocol holds

#393 `90182d7` ATT29 log. #394 `aedb99c` streaming phase-3
(tool-delta): fragment assembly by index fail-closed (name
redefinition, index gaps, truncated args), conjunction attestation
across wrappers, harness passthrough, endpoint tools-stream guard;
reviewer fixes for pre-relay name conflict + id-less synthesis
consistency. Live Hermes incremental tool leg PASS (2/2 dispatches
$0, pairing intact, validator passed). Streaming trilogy complete:
TEXT (phase-2) + tools (phase-3) incremental; structured-output
streaming remains explicitly refused (terminal validation design).

Still blocked: Kronos GPU bench (hold file). Deferred: Campaign 5
(no new hypothesis source), structured streaming. Owner-only: P06
arming, IBKR, BEA rotation, cooling/power check.

## ATT31 continuation (#396-#397) — 2026-12-29, safety protocol holds

#396 `7964faa` GLM packet-(b) retry: 429-persisted third window
(2/2 on decisive packet, stop honored) — native retention remains
unanswered; deterministic fill covers surfacing. #397 `cf049da` P06
shadow-record rehearsal on synthetic fixture: chained recording,
hash-chain verified, two-form idempotent rerun (no duplicates),
fail-closed negatives with no partial state; arming remains
owner-only, no forward/backdating claims.

Next: I5 fourth-issuer SEC snapshot (NVDA). Still blocked: Kronos
GPU bench (hold file). Owner-only: P06 arming, IBKR, BEA, cooling.

## ATT32 continuation (#398-#399) — 2026-12-29, safety protocol holds

#398 `d9237a9` ATT31 log. #399 `5174cfe` I5 NVDA snapshot: Assets
facts 16 + submissions 12, pattern-identical to AAPL/MSFT/AMZN,
cross-paired, 0 fallbacks. SEC PIT coverage now 4 issuers; I5
remains OPEN (FRED/ALFRED key-blocked).

Next: PAPER-V1 tracker claims audit vs repo evidence. Still
blocked: Kronos GPU bench (hold file). Owner-only: P06 arming,
IBKR, BEA rotation, cooling/power check.

## ATT33 continuation (#400-#401) — 2026-12-29, safety protocol holds

#400 `66ce1f8` ATT32 log. #401 `2046866` PAPER-V1 tracker audit:
all gate claims traced to on-main evidence (21/21 paths verified);
P01-P05+P07 DONE supported, P06/P08/P09/P10 supported OPEN — 6/10,
NOT READY, no upgrades/downgrades; P04 picomatch rationale corrected
to historical (GHSA withdrawn 2026-11-18, gate intact, not a fix).

Next: Kronos-small CPU real-market origin extension (bounded,
--skip-gpu path; GPU bench still hold-blocked). Owner-only: P06
arming, IBKR, BEA rotation, cooling/power check.

## ATT34 continuation (#402-#403) — 2026-12-29, safety protocol holds

#402 merge: ATT33 log. #403 `952c340` Kronos-small CPU extension:
preregistered 6 additional origins, HEAD-gated runner; first seed
1030.7s at threads=1 → projected ~13.7h exceeds box → projection
gate discarded all origins unscored, NO metrics claimed. CPU
extension infeasible under safety protocol; GPU path untouched
(hold file). Checkpoint tensor-match 136/136 + 96/96 verified.

Next: Campaign 5 formal trial (sticky-Qlib signals through campaign
gates; preregistered, expected discard on IC floor — formal closure
of the hypothesis). Owner-only: P06 arming, IBKR, BEA, cooling.

## ATT35 continuation (#404-#405) — 2026-12-29, safety protocol holds

#404 `974aa7d` ATT34 log. #405 `39393d6` Campaign 5 formal closure:
sticky-Qlib trial DISCARD 2/4 legs (IC floor + min-delta FAIL;
net/folds PASS), control reproduces #375 exactly, REJECTED persisted,
NR-2026-12-29-17. Hypothesis formally closed; no sweep taken.

Next: structured-output streaming design decision record. Still
blocked: Kronos GPU bench (hold file). Owner-only: P06 arming,
IBKR, BEA rotation, cooling/power check.

## ATT36 continuation (#406-#407) — 2026-12-29, safety protocol holds

#406 `b688b90` ATT35 log. #407 `2d1e2e1` structured-output streaming
decision: KEEP REFUSED — no real consumer needs incremental
structured streaming (council uses complete(); Hermes tools already
stream); relayed-then-rejected semantics rejected across options;
4 revisit triggers + 5-slice decomposition recorded if triggered.

Next: I5 fifth-issuer SEC snapshot (META). Still blocked: Kronos
GPU bench (hold file). Owner-only: P06 arming, IBKR, BEA, cooling.

## ATT37 continuation (#408-#409) — 2026-12-29, safety protocol holds

#408 `c4b3933` ATT36 log. #409 `1515e10` I5 META snapshot: Assets
facts 16 + submissions 10 (recent-window forms, limit not reached),
cross-paired, 0 fallbacks. SEC PIT coverage now 5 issuers; I5
remains OPEN (FRED/ALFRED key-blocked).

Next: roadmap I1-I9 remaining-gaps inventory (CPU-actionable items
only; GPU/owner-blocked listed separately). Still blocked: Kronos
GPU bench (hold file). Owner-only: P06 arming, IBKR, BEA, cooling.

## ATT38 continuation (#410-#411) — 2026-12-29, safety protocol holds

#410 `09f7135` ATT37 log. #411 `8c387b6` roadmap gaps inventory:
48 open acceptance items classified (18 CPU-actionable / 18
credential-key / 7 owner-only / 3 upstream-quota / 2 GPU-hold),
I2/I3 PASS-integration with no open items, PAPER-V1 6/10 NOT READY
unchanged. Ranked CPU queue headed by I9 OS-kill leg.

Next: execute I9 OS-kill/restart leg (rank #1 CPU item). GPU bench
still hold-blocked (todo remains open). Owner-only: P06 arming,
IBKR, BEA rotation, cooling/power check.

## ATT39 continuation (#412-#413) — 2026-12-29, safety protocol holds

#412 `f8b2bfc` ATT38 log. #413 `dea269f` I9 OS-kill leg: SIGKILL
mid-run (own process group, verified) + restart — append-only prefix
integrity in every namespace, zero duplicate orders/fills/keys,
checkpoint hashes recompute, SQLite integrity ok, no fabricated
session end. Preparation for I9 test 3/P09, not closure.

Next ranked CPU item: I5 split/dividend fixture. Still blocked:
Kronos GPU bench (hold file). Owner-only: P06, IBKR, BEA, cooling.

## ATT40 continuation (#414-#415) — 2026-12-29, safety protocol holds

#414 `22e83de` ATT39 log. #415 `5a3c1f6` I5 split/dividend fixture
(I5-SPLITFIX): PIT-adjusted series derived only from actions known
at cutoff (both timestamps gated), split/dividend math hand-verified,
fail-closed set pinned, existing loaders reused. Fixture leg only;
I5 demo not claimed closed.

Next ranked CPU item: I5 SEC amendment chain. Still blocked: Kronos
GPU bench (hold file). Owner-only: P06, IBKR, BEA, cooling.

## ATT41 continuation (#416-#417) — 2026-12-29, safety protocol holds

#416 `cedd102` ATT40 log. #417 `3db5299` I5 SEC amendment chain:
MSFT DividendsCommonStockCash real snapshot (376 rows, 4 chains,
0 fallbacks); changed-value chain $1,682M→$1,683M resolves
exact-second PIT (original until amendment acceptance 2012-01-27
20:04:25Z); no silent overwrite, archive joins validated.

Next ranked CPU item: I1 ETHUSDT slice. Still blocked: Kronos GPU
bench (hold file). Owner-only: P06, IBKR, BEA, cooling.

## ATT42 continuation (#418-#419) — 2026-12-29, safety protocol holds

#418 `5a44a9f` ATT41 log. #419 `23d7d54` I1 ETHUSDT slice: qualified
snapshot (3332 gapless bars, hash-pinned, BTC-default qualifier
rejects ETH fail-closed) + double-run BacktestEngine reconciliation
at exact economic identity; I1.1 ETH leg only, I1.5/I8-CRYPTO remain
credential-gated. Ranked CPU queue now at #5 (I5-EDGARTOOLS).

Still blocked: Kronos GPU bench (hold file, todo open). Owner-only:
P06 arming, IBKR, BEA rotation, cooling/power check.

## ATT43 continuation (#420-#421) — 2026-12-29, safety protocol holds

#420 `72b9219` ATT42 log. #421 EdgarTools comparison (rank #5):
edgartools 6.8.0 sidecar parse of pinned AAPL snapshot — values
agree 16/16, filings 12/12, but frame dropped and date-granular
PIT admits 10.0-13.1h early; verdict keep direct SEC path
authoritative, EdgarTools not adopted as facts source.

Next ranked item #6: I4 ModernFinBERT provenance/license audit.
Still blocked: Kronos GPU bench (hold file). Owner-only: P06, IBKR,
BEA, cooling.

## ATT44 continuation (#421-#423) — 2026-12-29, safety protocol holds

#422 `0886aed` ATT43 log. #423 `bd0d5b0` I4 ModernFinBERT
provenance audit (rank #6): pinned cache identity verified,
Apache-2.0 card-level both hops, training-data chain undisclosed
upstream ("synthetic and real financial data...automated AI agentic
pipeline") — DEFER qualification, challenger-only, no bundling.
#421 `ff5289c` EdgarTools diff (rank #5; ruff import-order fix,
offline outputs identical).

Next ranked item #7: I5-BARS manifest. Still blocked: Kronos GPU
bench (hold file). Owner-only: P06, IBKR, BEA, cooling.

## ATT45 continuation (#424-#425) — 2026-12-29, safety protocol holds

#424 `102412c` ATT44 log. #425 `cb92c47` I5-BARS (rank #7):
hash-pinned SPY/TLT manifest from existing frozen snapshot
(2,766 bars each 2015-2025, pin matches roadmap/test pins);
AAPL bars honestly missing (G1) — no fetch, no fabrication;
gaps G1-G7 recorded. I5 remains OPEN.

Next ranked item #8: I7-OPTUNA preregistration memo (no execution).
Still blocked: Kronos GPU bench (hold file). Owner-only: P06, IBKR,
BEA, cooling.

## ATT46 continuation (#426-#427) — 2026-12-29, safety protocol holds

#426 `c48eec0` ATT45 log. #427 `672262d` I7 Optuna preregistration
(rank #8, memo only): 40-trial cap, 3-param space from #375 config,
multiplicity carried (floor 0.070 at full budget, expected discard
stated), sealed holdout untouched, compute ceiling 2260s vs 3600s
cap. Execution is a gated second slice; I7 stays OPEN.

Next ranked item #9: I8-IBADAPTER offline qualification. Still
blocked: Kronos GPU bench (hold file). Owner-only: P06, IBKR
account, BEA, cooling.
