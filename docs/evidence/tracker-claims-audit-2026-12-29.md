# PAPER-V1 tracker claims audit — 2026-12-29

Read-only audit of `AdvisorAI_Paper_Readiness_Tracker.md` against evidence
on `origin/main` (`5174cfea7b605780099ea85c47b9848bf009252a`, merge of
#399). No network, no inference, no venue contact. Code spot-checks were
targeted and CPU-only (threads=1, `nice`): `tests/research/test_btc_spot.py`
8 passed, `tests/research/test_p07_rehearsal.py` 4 passed (2026-12-29,
project venv against this worktree's `src/`).

Verdicts: **supported** = on-main evidence backs the claim;
**stale** = true when written, superseded by later on-main evidence;
**unsupported** = no on-main backing (would compel a downgrade);
**understated** = tracker claims less than the evidence shows (prep
advanced, acceptance not met — never an upgrade by itself).

## Per-gate verdicts

| Gate | Tracker claim | Backing evidence on main | Verdict |
|---|---|---|---|
| Header | Complete 6/10, Open 4, NOT READY; done = P01–P05 + P07 | Row recount: DONE P01, P02, P03, P04, P05, P07; OPEN P06, P08, P09, P10. Work-log ATT13–ATT31 entries (#329–#397) repeatedly state "PAPER-V1 unchanged: 6/10 NOT READY" | **supported** |
| P01 | DONE (sim fill reconciles; Testnet read-only + lifecycle pass; no fill observed, not P03 evidence) | Mechanisms on main: `scripts/smoke_binance_spot_testnet.py`, `scripts/qualify_binance_spot_testnet_lifecycle.py`, lifecycle tests in `tests/integrations/`; lifecycle run `20261114T014319.347437Z` also cited in `docs/runbooks/binance-spot-testnet.md:119`. Caveat: the simulator ledger was removed (tracker itself says so) and venue run artifacts live under gitignored `var/` / `artifacts/` (only `artifacts/.gitkeep` is tracked), so this leg is corroborated by on-main records, not re-runnable from a fresh clone | **supported** (private-artifact caveat) |
| P02 | DONE (owner canary `120b7419…`, SESSION READY, clean deadline stop, reconciled, leases released, `p02_certified: true`, 0 submissions) | `scripts/launch_testnet_paper.py`, `scripts/validate_testnet_canary_evidence.py`, `tests/session/test_canary_evidence_validator.py` + bounded-launch/hydration suites on main; closure chain in `docs/paper-v1-work-log.md`. Caveat: canary session/ledger are private (`var/`, `.gitignore:21`), not in a fresh clone | **supported** (private-artifact caveat) |
| P03 | DONE (post-fix venue fill `BTCUSDT:2994757`, exact reconciliation, restart no resubmission, validator 18/18 exit 0; pin `1e2138c`, manifest SHA-256 `535cfeba…b718d5a`) | Independent re-verification recorded on main at `docs/paper-v1-work-log.md:40-54` (validator exit 0, 18/18, manifest SHA recomputed matching); `scripts/probe_binance_spot_testnet_fill.py`, `scripts/validate_binance_fill_evidence.py`, `tests/integrations/test_binance_spot_fill_probe.py` + fill-during-cancel tests on main; merge `b64d5c0` and pin `1e2138c` are ancestors of HEAD. P03 pin preserved by this audit | **supported** |
| P04 | DONE (owner override 2026-11-18 — Dashboard audit excepted) | Merge `536c517` (#215) and reviewed head `7b05ce6` are ancestors of HEAD; independent verification at `docs/paper-v1-work-log.md:56-100` (189 research tests, exact fixture replay). **But the Dashboard rationale is superseded:** GHSA-fc5q-39xc-vjpf was withdrawn 2026-11-18, the audit gate in `.github/workflows/ci.yml:92` is intact and green via withdrawal, and no patched release exists (locked picomatch still 4.0.5; latest 4.0.7 still affected) — `docs/security/picomatch-ghsa-fc5q-39xc-vjpf.md` (merged #235), work-log 2026-12-10 entry. Green-by-withdrawal is not a fix and must not be recorded as one | **stale rationale** (DONE status supported; exception text corrected in tracker) |
| P05 | DONE (pinned replayable inputs; PIT, completion, freshness/gap, provenance, fail-closed; equity/bond calendars + corporate actions; model identity pinned) | `docs/plans/btc-input-qualification-evidence.md` (3332 bars, hash `1ee07b5b…53dce`, fail-closed demos), `src/advisorai/research/skills.py` + `tests/research/test_skills.py`, candidate pin `btc-tsmom-63d-longflat-v1` in `docs/plans/btcusdt-paper-v1-candidate.md`; closure on merged base recorded in work-log 2026-11-18 (`f499709`); spot-check `test_btc_spot.py` 8/8 on 2026-12-29. Note: the handoff doc's "P05 itself stays OPEN" line predates the P04 merge and is superseded by that closure record. Owner accepted the handoff without a second-machine re-fetch (stated in the doc) | **supported** |
| P06 | OPEN (needs preregistered forward evidence + owner approval; earliest verdict 2027-06-05) | `docs/plans/btcusdt-paper-v1-candidate.md` (Amendments 1–11), `docs/plans/p06-forward-window-audit-2026-12-10.md` (181 decisions; 2027-06-05 correction already in tracker; usable prospective scored evidence: none at 2026-12-10), owner packet `docs/plans/p06-owner-arming-packet.md` (`SHADOW_LIVE_ARMED` unset at its 2026-12-11 check; this audit made no network check), scorer `scripts/score_btc_forward.py` (INCOMPLETE never ACCEPT). Prep advanced since the tracker text: shadow-record rehearsal merged #397 (`cf049da`, `docs/plans/p06-shadow-record-rehearsal-2026-12-29.md`) — March-2024 fixture only, explicitly not forward evidence. No acceptance evidence exists | **supported** (OPEN correct; prep understated) |
| P07 | DONE (bounded intake → handoff → replay → registry; retries/cancel-restart; accepted+rejected retrieval; Hermes deferred) | `scripts/rehearse_p07_fixture.py`, `tests/research/test_p07_rehearsal.py` + `test_p07_session.py` + `test_registry_dsl_jobs.py` on main; live re-verification on merged base recorded in work-log 2026-11-18 (`3847694`: 2 accepted + 1 rejected, rerun/crash-resume idempotent, `KEEP`/`DROP` retrieval); spot-check 4/4 on 2026-12-29. Caveat: demonstrated as an agent-run hermetic fixture demo (tracker bullet says so); the "owner-started" leg rests on the accepted, disclosed closure record, not an owner-run artifact on main | **supported** (fixture caveat) |
| P08 | OPEN (needs P06-approved strategy; integrated end-to-end run) | Prep on main exceeds the tracker's Nov-2026 snapshot: strategy gate #224 merged (`cd3bb4d`), `docs/paper-v1-p08-integration-gapmap.md` (harness proves rejection/abstention/routing legs on fixture data), `tests/session/test_p08_prep_script.py` + `test_strategy_approval_gate.py`. Acceptance still needs the P06-approved strategy and non-fixture integrated evidence (gapmap, "rows OPEN") | **supported** (OPEN correct; prep understated) |
| P09 | OPEN (integrated fault proof, not disconnected unit tests) | Offline fault suites exist (`tests/session/test_integrated_fault_recovery.py`, #222 lineage) and the P08 harness exercises stale/outage/ambiguous-ack/mismatch/estop against the in-memory paper venue — but the criterion explicitly requires evidence from the integrated release, and the gapmap records that non-fixture venue-path evidence is still missing | **supported** (OPEN correct) |
| P10 | OPEN (qualification campaign + owner sign-off) | `docs/paper-v1-p10-campaign-prep.md` is explicitly preparation-only/BLOCKED on P08+P09; no campaign sessions on a qualified revision are recorded in the work-log (ATT entries are research waves, not P10 sessions) | **supported** |

## Cross-checks

- **Merge ancestry:** `536c517` (#215), `f5d053b` (#216), `7b05ce6`,
  `b64d5c0`, `1e2138c` (P03 pin), `cd3bb4d` (#224), `cf049da` (#397) are
  all ancestors of `origin/main@5174cfe`. Dated merge notes in the tracker
  (including "Count unchanged: 4/10" in Merge note 2) were true when
  written and were superseded the same day by the recorded P05/P07
  closures — historical text, not edited.
- **Roadmap I1–I9** (`docs/plans/native-first-integration-roadmap.md`):
  I1 IN PROGRESS, I2 PASS (INTEGRATION), I3 PASS (INTEGRATION),
  I4 IN PROGRESS, I5 OPEN, I6 OPEN, I7 OPEN, I8 OPEN, I9 IN PROGRESS.
  Consistent with the tracker: the roadmap states integration PASS is
  not PAPER ADMITTED (its lines 43 and 534) and the I9 notes record "no
  PAPER-V1 row flips", so I2/I3 PASS marks do not understate P06/P08.
  Minor: the roadmap status-table header date (2026-11-23) predates the
  December row updates — flagged here, not edited (out of tracker scope).
- **Work-log ATT consistency:** ATT13–ATT31 entries (#329–#397) never
  flip a PAPER-V1 row; each restates 6/10 NOT READY with P06 arming as
  an owner-only blocker. No ATT entry claims P08–P10 acceptance.
- **Tracker internal stale text:** the "First actions" section still
  instructs closing P02/P04 — baseline-era instructions superseded by
  the row statuses. Annotated in the tracker audit note rather than
  rewritten.

## Tracker corrections made (conservative, evidence-compelled)

1. **P04 Dashboard exception (stale).** Row annotation and a new dated
   audit note record that the exception was historical: the advisory
   was withdrawn 2026-11-18 and the intact audit gate is green via
   withdrawal, with no patched picomatch release (locked 4.0.5). No
   criterion is newly claimed as met by a fix; the DONE count and the
   owner-override history are unchanged.
2. **P06/P08 prep inventory (understated).** The audit note records the
   #397 P06 rehearsal (fixture-only) and merged P08 prep (#224, gapmap)
   so the tracker no longer reads as if prep stopped in November.
   No row flips: neither meets its acceptance criterion.

## Corrections deliberately not made

- **No downgrades.** No DONE gate is unsupported on main: each has
  scripts/tests plus a work-log verification or closure record on main.
  Private run artifacts (`var/`, removed simulator ledger) limit
  clone-level re-verification for P01/P02/P07 legs — a durability risk
  recorded above, not contrary evidence, and the P03 manifest hash is
  already pinned in full in the tracker.
- **No upgrades.** P06–P10 lack their documented acceptance evidence
  (forward scored window, approved-strategy integrated run, integrated
  fault evidence, campaign + sign-off). Prep merges (#224, #397) do
  not change that.
- **No picomatch "fixed" claim.** Withdrawal ≠ patch; gate left intact,
  no version bumps (per `docs/security/picomatch-ghsa-fc5q-39xc-vjpf.md`
  watch criteria).
