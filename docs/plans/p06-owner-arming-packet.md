# P06 owner-arming packet — BTCUSDT forward shadow window (nothing armed by this packet)

Status: **owner decision packet, revised on PR #256 with the code guard in
§2/§5. This packet arms nothing: it sets no repository variable and
dispatches no workflow.** The owner executes §2 manually if, and only if,
they choose to arm. Line references to the workflow are as of this
revision (the `fresh_start` input and fresh-chain header comment shifted
later lines by +14 vs the first packet draft).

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
| Latest successful `btc-shadow-record` run on `main` | run `44218285623` (push, 2026-11-18) `completed/success` — a **rehearsal** (fixture) run. The workflow's unfiltered latest-success prior lookup would hand this rehearsal artifact to the first live run; §2's fresh-chain guard exists precisely to refuse that |
| `btc-shadow-dry-run.yml` schedule on `main` | latest run `48585772540` (2026-12-10T15:53Z) `success` in ~75 s; logs-only artifact, **no bars, receipts, decisions, or fills** — never scoreable evidence |
| Scored prospective decisions to date | **none** |

These are the expected pre-arming facts. If any differs, stop and reconcile
before proceeding; do not arm on top of unexplained state.

## 1. What arming does (and does not do)

Arming flips one repository variable. It does not add credentials, venue
contact, orders, or scoring to the workflow:

- The live job (`record-live`) refuses unless **all three** hold: run ref
  is `refs/heads/main`, variable `SHADOW_LIVE_ARMED` is exactly `"true"`
  (gate test, `btc-shadow-record.yml:165`), and the record script receives
  `--allow-live` with `BTC_SHADOW_LIVE_ARMED` set from the same variable
  (:256,264).
- Each successful run rebuilds the frozen snapshot, verifies its pinned
  SHA-256 (`1ee07b5b…53dce`, :175,181), collects the read-only public
  forward segment, qualifies inputs, builds segment-bulk receipts, records
  decisions/fills, verifies the prior run's artifact chain append-only, and
  uploads `shadow-record-state` (retention 365 days, :271-277).
- **Fresh-chain guard (code, this PR):** prior selection still defaults to
  the latest successful run, which may belong to the *other* mode. The
  record script now refuses a prior whose report `mode` differs from the
  run mode — before copying any byte — in both directions (rehearsal prior
  → live run, and live prior → rehearsal run). A genuinely new chain is
  explicit only: dispatch with `fresh_start=true` (seeds nothing, passes
  `--fresh-start`). Absent any prior, a run starts a fresh chain as before.
- No scoring happens in either workflow mode (workflow header). Scoring is
  the separate offline scorer (§5 step 6).
- Workflow permissions are `contents: read` + `actions: read` (:70-72);
  checkout uses `persist-credentials: false`. The `GH_TOKEN`
  (`github.token`) is used only to list/download prior state.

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
  -f fresh_start=true \
  -f dates=2026-12-04,2026-12-05,2026-12-06,2026-12-07,2026-12-08,2026-12-09 \
  -f recorded_at_ms="$STAMP_MS"
```

Input names/values are exactly the workflow's `workflow_dispatch` inputs.
**`fresh_start=true` is required on this first live dispatch** and this is
the one place it may be used: the latest successful run on `main` is the
rehearsal run `44218285623` (§0), so without it the workflow would download
that rehearsal artifact as prior and the script's mode guard would refuse
the run closed (safe, but the backfill would not happen). With
`fresh_start=true` the run seeds nothing, starts the live chain, and
passes `--fresh-start`. Do **not** also pass `prior_run_id` (the workflow
refuses that combination). **Never use `fresh_start=true` again once a
live success exists** — it would start a new chain and orphan every
already-recorded date. After the first live success, the latest-success
lookup yields a live prior and seeding is correct chain continuation.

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
prior-mode mismatch (rehearsal↔live inheritance refused, §1),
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
| **2027-06-05 01:30** | **Earliest guaranteed verdict run**: first run that receives the Jun 4 bar (the Jun 2 trade's T+2 fill completes 2027-06-05T00:00Z); that run writes no Jun 4 decision (`beyond_window`, §5 step 6) but observes the Jun 2 fill, and scoring can complete from its state + rebuilt segments (audit §3) |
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
   per table)** — reconstruct the scorer's three exact input directories
   on the owner's machine, then run the merged scorer
   (`scripts/score_btc_forward.py:5-8`). The workflow never uploads the
   snapshot/forward segments, so both are rebuilt deterministically from
   public data with the same commands the workflow itself uses:

   ```bash
   # (a) latest LIVE shadow state — pick the run, download with explicit --dir
   gh run list --workflow btc-shadow-record.yml --branch main \
       --status success --limit 5
   #   take the newest successful run whose downloaded report.json has
   #   "mode": "live" (a rehearsal report here = wrong run; do not score it)
   mkdir -p /tmp/p06-verdict
   gh run download <live-run-id> --name shadow-record-state \
       --dir /tmp/p06-verdict/state
   jq '{mode, processed: (.processed|length), beyond_window}' \
       /tmp/p06-verdict/state/report.json
   #   expect: mode=live; processed = dates handled by that single run

   # (b) frozen snapshot (identical args to the workflow rebuild step)
   python scripts/fetch_btcusdt_snapshot.py \
       --start 2017-08 --end 2026-09 --out /tmp/p06-verdict/snapshot
   #   expect printed: bars_sha256: 1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce
   #   (any other hash = wrong/stale snapshot; stop, do not score)

   # (c) forward segment (collects every complete post-snapshot bar,
   #     including the Jun 4 fill bar once it has completed)
   python scripts/collect_btc_forward.py \
       --snapshot /tmp/p06-verdict/snapshot --out /tmp/p06-verdict/forward
   #   expect JSON with handoff 2026-09-30 -> 2026-10-01 and
   #   complete_bars covering through at least 2027-06-04

   # (d) score
   python scripts/score_btc_forward.py \
       --state-dir /tmp/p06-verdict/state \
       --snapshot-dir /tmp/p06-verdict/snapshot \
       --forward-dir /tmp/p06-verdict/forward \
       --out /tmp/p06-verdict/verdict.json; echo "exit=$?"
   ```

   Expect exit 2 INCOMPLETE naming the smallest next step while anything is
   missing/pending; exit 0 with `verdict: ACCEPT|REJECT`,
   `window_complete: true`, `missing_dates: []`, `stray_dates: []`,
   `pending_fills: {}` only when all 181 dates and fill observability are
   satisfied.

   **Jun 4 mechanism (recording-side stop, code in this PR):** the Jun 5
   01:30 schedule necessarily runs with `dates=2027-06-04`, one day past
   the window. In live mode the recorder now passes
   `decision_window_end=2027-06-02` (`FORWARD_WINDOW_END` in
   `btc_shadow_log.py`, test-pinned equal to the scorer's `WINDOW_END`):
   Jun 4 creates **no decision record** (the run report's
   `beyond_window: ["2027-06-04"]`), while the same run still collects the
   Jun 4 bar into its view and observes the Jun 2 trade's fill from it —
   that bar then reaches the scorer through the rebuilt forward segment
   in step (c) above. Justification against the preregistration:
   Amendment 2 pins exactly the first 181 scored decisions,
   `2026-12-04..2027-06-02` (`btcusdt-paper-v1-candidate.md:128-130`), so
   a Jun 4 decision would be an unpreregistered 182nd record; and
   Amendment 11 pins that the window is never moved to accommodate a
   pending fill (:364-366) — the fill bar must be *observable* without
   the window *extending*. The scorer's stray rejection is deliberately
   **not** loosened: an out-of-window record still fails closed as
   INCOMPLETE; the fix is that recording no longer creates one. Verify in
   the Jun 5 run's `report.json`: `beyond_window` contains `2027-06-04`
   and `decisions.jsonl` in state (a) contains no `2027-06-04` row.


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

- Must not use `fresh_start=true` (or `--fresh-start` with a prior) to dodge
  the mode guard, and never after a live chain exists (§2 step 2) — that
  orphans recorded dates. Cross-mode inheritance is refused, not worked
  around.
## 7. Deviation log (PR #256 review revision, 2026-12-11)

Packet-only revision was insufficient; these code/workflow deviations from
the first packet draft are intentional, reviewed here, and preserve every
acceptance criterion (181 decisions, exclusive cutoff, fail-closed,
no arming by agents):

1. **Fresh-chain guard (P0).** First draft assumed "no prior successful run"
   for the first live run. Live state shows a successful *rehearsal* run
   (`44218285623`) on `main`, and prior selection is an unfiltered
   latest-success lookup — fixture rows would have seeded the live chain.
   Deviation: record script refuses cross-mode priors in both directions;
   workflow gains an explicit dispatch-only `fresh_start` input used
   exactly once, on the first live dispatch (§2 step 2).
2. **Jun 4 recording stop (P1).** First draft treated a possible Jun 4
   stray as an owner-time decision. Traced through: the Jun 5 schedule
   *necessarily* dispatches `dates=2027-06-04`, so the stray was certain,
   not possible, and the scorer would stay INCOMPLETE forever. Deviation:
   live recording stops creating decisions after 2027-06-02
   (`decision_window_end`); the Jun 4 bar still enters the view/fill
   observability and the rebuilt forward segment. Scorer stray rejection
   unchanged. Justified in §5 step 6 (Amendment 2 :128-130; Amendment 11
   :364-366).
3. **Verdict inputs (P1).** First draft said "download state plus segments"
   without commands; the workflow uploads no segments. Deviation: §5
   step 6 now reconstructs all three scorer input dirs with the workflow's
   own fetch/collect commands and a pinned-hash check.
