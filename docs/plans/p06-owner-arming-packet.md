# P06 owner-arming packet — BTCUSDT forward shadow window (nothing armed by this packet)

Status: **owner decision packet. Docs only. This packet arms nothing: it sets
no repository variable and dispatches no workflow.** The owner executes §2
manually if, and only if, they choose to arm.

Sources cross-checked line-by-line 2026-12-11 against, on
`origin/main@b450cb9` (includes merged PR #231 scorer and PR #236 audit):

- `docs/plans/p06-forward-window-audit-2026-12-10.md` (derivations, timing,
  Dec 4–10 verdicts, 2027-06-05 correction)
- `docs/plans/btcusdt-paper-v1-candidate.md` Amendments 1–11 (181 count,
  window `2026-12-04..2027-06-02`, turnover cap 60, exclusive cutoff)
- `.github/workflows/btc-shadow-record.yml` (live gate, inputs, schedule)
- `.github/workflows/btc-shadow-dry-run.yml` (collection-health only)
- `scripts/score_btc_forward.py` (merged scorer; exit 0 = verdict,
  exit 2 = INCOMPLETE, never ACCEPT)

## 0. Live state at packet time (read-only checks, 2026-12-11T03:58Z)

| Check | Result |
| --- | --- |
| `gh variable list` | **empty** — `SHADOW_LIVE_ARMED` is unset |
| `btc-shadow-record.yml` schedule on `main` | registered (`cron: "30 1 * * *"`), latest run `48583848899` (2026-12-10T15:43Z) `completed/failure`, failing at step `Refuse unless live is armed on the default branch`, `Record live day` skipped, no artifact |
| `btc-shadow-dry-run.yml` schedule on `main` | latest run `48585772540` (2026-12-10T15:53Z) `success` in ~75 s; logs-only artifact, **no bars, receipts, decisions, or fills** — never scoreable evidence |
| Scored prospective decisions to date | **none** |

These are the expected pre-arming facts. If any differs, stop and reconcile
before proceeding; do not arm on top of unexplained state.

## 1. What arming does (and does not do)

Arming flips one repository variable. It does not add credentials, venue
contact, orders, or scoring to the workflow:

- The live job (`record-live`, `btc-shadow-record.yml:136-250`) refuses
  unless **all three** hold: run ref is `refs/heads/main` (:147), variable
  `SHADOW_LIVE_ARMED` is exactly `"true"` (:149), and the record script
  receives `--allow-live` with `BTC_SHADOW_LIVE_ARMED` set from the same
  variable (:231,237).
- Each successful run rebuilds the frozen snapshot, verifies its pinned
  SHA-256 (`1ee07b5b…53dce`, :159,165), collects the read-only public
  forward segment, qualifies inputs, builds segment-bulk receipts, records
  decisions/fills, verifies the prior run's artifact chain append-only, and
  uploads `shadow-record-state` (retention 365 days, :244-250).
- No scoring happens in either workflow mode (:16). Scoring is the separate
  offline scorer (§5 step 6).
- Workflow permissions are `contents: read` + `actions: read` (:56-58);
  checkout uses `persist-credentials: false` (:144). The `GH_TOKEN`
  (`github.token`) is used only to list/download prior state (:213,224).

## 2. Exact arm sequence (owner only)

Run these in order. Steps 1–3 are shell commands on the owner's machine;
digit/account secrets are never involved (public data only, §3).

### Step 0 — re-verify preconditions

```bash
gh variable list                                    # expect: (empty) before arming
gh workflow list | grep btc-shadow                  # expect: both workflows "active"
git fetch origin && git log --oneline origin/main -1  # expect: includes merged #231 + #236
```

### Step 1 — set the variable (the only arming action)

```bash
gh variable set SHADOW_LIVE_ARMED --body "true"
gh variable list      # expect: SHADOW_LIVE_ARMED   true
```

The value must be exactly `true` — the gate test at
`btc-shadow-record.yml:149` is a string equality test; `True`, `1`, or
`yes` fail the gate and the run fails loudly (safe direction).

### Step 2 — one-off backfill dispatch for Dec 4–9 placeholders

Dispatch **after** step 1, **before** the next 01:30 UTC schedule run
(concurrency group `btc-shadow-record`, `cancel-in-progress: false`,
:60-62, serializes the two runs if they collide):

```bash
STAMP_MS=$(date +%s%3N)   # true dispatch instant; NEVER a future stamp
gh workflow dispatch btc-shadow-record.yml --ref main \
  -f mode=live \
  -f dates=2026-12-04,2026-12-05,2026-12-06,2026-12-07,2026-12-08,2026-12-09 \
  -f recorded_at_ms="$STAMP_MS"
```

Input names/values are exactly the workflow's `workflow_dispatch` inputs
(:32-51). Do **not** pass `prior_run_id` (defaults to latest successful run,
:215-221; there is none yet, so the run starts a fresh chain, :226).

Expected per-date outcomes (audit §4; cutoffs are exclusive —
decision date D must record strictly before D+2 00:00 UTC):

| Dates | Expected written outcome |
| --- | --- |
| Dec 4–8 | `abstained=True, missed=True`, signal 0, no fill — valid missed placeholders (their cutoffs, Dec 6–10 00:00Z, have already passed at any Dec 10+ dispatch) |
| Dec 9 | **Depends on the stamp.** Stamp before `2026-12-11T00:00:00Z` (epoch ms `1796947200000`): bulk receipts are generated minutes *after* the stamp during the run, so receipt > record time → quarantined placeholder (`abstained=True, missed=False`), never scored. Stamp at/after `2026-12-11T00:00:00Z`: clean missed placeholder like Dec 4–8. Either way it is a recorded placeholder that holds the prior position — **not** a scored decision. |
| Dec 10 | **Not in this dispatch.** Dec 10 is handled by the schedule (step 3). Including it here would write nothing for Dec 10 (bar still forming at dispatch; recorder skips) and gains nothing. |

Accepted side effect (audit §4): writing Dec 4–9 placeholders stamped at
dispatch sets the scorer's benchmark entry at the first open after that
first record. This is disclosed, small, and consistent with Amendment 10;
the owner accepts it by dispatching.

### Step 3 — Dec 10 via the next 01:30 schedule (the first genuinely scored day)

The schedule records exactly `dates=yesterday` and generates its stamp
**after** collection (`stamp_ms=$(date +%s%3N)` in the resolve step, :207-209),
so receipts precede the stamp and the record can score. Rule:

- **Armed before the 2026-12-11 01:30 UTC run** → that run records the
  Dec 10 bar genuinely (before its Dec 12 00:00Z cutoff), provided the step-2
  backfill has finished or queues ahead of it (concurrency serializes).
- **Armed after that run has already gate-failed** → Dec 10 gets no schedule
  record (the schedule only ever records yesterday, :207-208). Dec 10 then
  needs an explicit dispatch placeholder while armed: dispatched before
  Dec 12 00:00Z it lands quarantined (same receipt-after-stamp mechanism as
  Dec 9), after it lands missed. Either is a valid placeholder; **never**
  claim Dec 10 as scored in that case.
- From then on, every 01:30 run records the previous day automatically.
  No further dispatch is needed for daily recording.

### Step 4 — let the schedule run; disarm is one command (§4)

Do not dispatch per-day. The window needs all 181 dates recorded
(placeholders included); a date with no record stays missing forever unless
explicitly dispatched (audit §4, window-completeness).

## 3. Cost, frequency, credentials

- **Frequency:** one scheduled live run/day at 01:30 UTC (:29-31), plus the
  single step-2 backfill dispatch, plus the already-running daily dry-run
  (unchanged by arming).
- **Runtime estimate:** the dry-run twin (same snapshot rebuild + forward
  collection) completed in ~75 s on 2026-12-10 (run `48585772540`). The live
  job adds input qualification ×2, receipt building, recording, and state
  verification, under a 60-minute timeout (:140). Expect **a few minutes
  per run**, not tens of minutes; the timeout is a ceiling, not a plan.
- **Cost: $0.** This repository is public (`gh repo view` →
  `visibility: PUBLIC`, checked 2026-12-11), and standard GitHub-hosted
  runners are free for public repositories. Artifact storage
  (`shadow-record-state`, 365-day retention) is likewise within the public
  allowance at this size (one small JSONL state per day).
- **Credentials needed: none.** All inputs are public (Binance public
  archive/feed via the snapshot/forward collectors); no API keys, no
  `secrets.*` references exist in either workflow. The only token is the
  automatic `github.token`, scoped by `permissions: contents: read,
  actions: read` (:56-58). Never add a secret for this window.

## 4. Stopping conditions and disarm

**Disarm (complete stop):**

```bash
gh variable delete SHADOW_LIVE_ARMED
gh variable list        # expect: (empty)
```

Effect: the next schedule/dispatch fails at the gate step (:145-150) and
records nothing. Already-uploaded `shadow-record-state` artifacts are
unaffected, and re-arming later resumes the chain from the latest
successful run (:217-224). Two consequences to know before disarming
mid-window:

1. Every day disarmed is a day with **no record**. The schedule will not
   catch up (yesterday only). That date stays missing — and the scorer
   stays INCOMPLETE — until an explicit placeholder dispatch is made while
   armed (will land missed or quarantined per §2 timing rules).
2. Disarm after the final needed run (see §5) is the clean end state; the
   owner should disarm promptly once scoring is done rather than leave
   `SHADOW_LIVE_ARMED=true` set indefinitely.

**Fail-closed stops that need no owner action:** snapshot hash mismatch
(:165), tampered/mixed prior state (chain verification, :20-22), recorder
argument validation, and the scorer's INCOMPLETE exits (§5 step 6) all stop
the affected run/decision loudly and write nothing scoreable. A failed
nightly run is a missing date, not a corrupted one — treat repeated
failures as a stop-and-investigate condition, not a retry loop.

**Scorer exit behavior is the verdict gate:** exit 0 only with a complete
window (ACCEPT/REJECT per Amendment criteria: strategy net > 0 and
> buy-and-hold at identical 20 bps, turnover ≤ 60); exit 2 = INCOMPLETE
(missing dates, stray out-of-window records, or pending fills) — **never
ACCEPT, never a pass**.

## 5. Timeline and verification commands

| When (UTC) | Event |
| --- | --- |
| 2026-12-04..2027-06-02 | 181 scored decision bar-dates (`WINDOW_START/WINDOW_END/WINDOW_DECISIONS` pinned in `scripts/score_btc_forward.py:47-50`) |
| 2026-12-11 01:30 | First genuinely scored schedule record (Dec 10 bar) if armed in time (§2 step 3) |
| 2027-06-03 01:30 | Records the last decision bar, 2027-06-02 (cutoff 2027-06-04T00:00Z) |
| **2027-06-05 01:30** | **Earliest guaranteed verdict run**: first run that receives the Jun 4 bar (the Jun 2 trade's T+2 fill completes 2027-06-05T00:00Z) and can score it (audit §3) |
| Conditional 2027-06-03 | If 2027-06-02 does **not** trade, no fill extends the horizon and scoring can complete after the Jun 3 run. Conditional on the final signal — cannot be promised ex ante |

Verification at each step (expected outputs):

1. **Pre-arm** — commands in §2 step 0. Expect: variable list empty; both
   `btc-shadow-*` workflows `active`; `main` includes #231/#236.
2. **Arm** — `gh variable list`. Expect exactly `SHADOW_LIVE_ARMED   true`.
3. **Backfill** — `gh run list --workflow btc-shadow-record.yml --branch main --limit 3`
   then inspect the dispatch run: expect `completed/success`, artifact
   `shadow-record-state` present, and (after download) `decisions.jsonl`
   rows for Dec 4–9 all `abstained` (Dec 4–8 `missed=True`; Dec 9 per §2
   stamp rule), signal 0, no fills for those dates.
   `gh run download <id> --name shadow-record-state` is read-only.
4. **First schedule day** — next 01:30 run `completed/success`; its
   `decisions.jsonl` gains a non-abstained Dec 10 row (if §2 step 3 timing
   held) with receipts ≤ record stamp.
5. **Daily health** — the dry-run twin must also stay green (collection
   health only); a red dry-run predicts forward-collection trouble for the
   live run. Live failures at the gate step after arming mean the variable
   was unset/changed — check `gh variable list` before anything else.
6. **Verdict (offline, after 2027-06-05 01:30 run; conditional Jun 3 case
   per table)** — download the latest `shadow-record-state` plus the
   snapshot/forward segments the run used, then run the merged scorer
   exactly as documented in its header (`scripts/score_btc_forward.py:5-8`):

   ```bash
   python scripts/score_btc_forward.py \
       --state-dir /tmp/shadow-state \
       --snapshot-dir /tmp/btcusdt-snapshot \
       --forward-dir /tmp/btc-forward
   ```

   Expect exit 2 INCOMPLETE naming the smallest next step while anything is
   missing/pending; exit 0 with `verdict: ACCEPT|REJECT`,
   `window_complete: true`, `missing_dates: []`, `pending_fills: {}` only
   when all 181 dates and fill observability are satisfied. One known
   check for the Jun 5 artifact: confirm no unexpected out-of-window
   decision rows were written for Jun 4 — the scorer reports strays by
   name in `stray_dates` and stays INCOMPLETE (exit 2) rather than scoring
   around them; resolve as an owner decision at that time, never by
   editing records.

## 6. What agents must NOT do

- **Must not arm anything**: no `gh variable set/delete`, no live
  `workflow_dispatch`, no `--allow-live`, on the owner's behalf or otherwise.
  Arming is the owner's manual act (§2); an agent that finds
  `SHADOW_LIVE_ARMED` already set must report it, not toggle it.
- Must not supply a future or guessed `recorded_at_ms` to make a dispatch
  "score" — that fabricates decision time and is invalid prospective
  evidence (audit §4). Stamp is the true dispatch instant or nothing.
- Must not present missed/quarantined placeholders, dry-run artifacts,
  rehearsal/fixture runs, or Testnet prices as scored evidence or returns.
- Must not compute signals/returns on real post-freeze bars outside the
  recording design, tune the window/costs/cap, or move `WINDOW_START/END`.
- Must not add secrets/credentials to either workflow, widen
  `permissions:`, or contact any venue. Public data only (§3).
- Must not edit, delete, or backfill decision/fill records after the fact;
  quarantine is final and the state chain is append-only.
- Must not flip any P06 tracker row on the basis of this packet. P06 stays
  **OPEN** until 181 recorded dates with fill observability produce a
  scorer verdict (§5 step 6).
