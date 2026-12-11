# P06 forward-window audit — 2026-12-10 (read-only; nothing armed)

Status: **audit memo. No approval. No arming. No signal or return computed
on any real post-freeze bar during this audit.** Scope: derive the
181-decision requirement and the earliest-verdict date from the approved
criteria, audit the one-off Dec 4–10 backfill dispatch proposed in PR #231,
and inventory already-usable prospective evidence. Sources are cited by
file:line against `origin/main@072e7c7` plus PR #231's patch (branch
`omp/p06-forward-qualification`, read via `gh pr diff 231`; that branch was
not edited or armed).

## 1. Where 181 comes from (and what it is not)

Approved text, in governing order (later amendments supersede):

- Formation: **63 closes** — position `+1` iff `close[T-1] > close[T-1-63]`
  (`btcusdt-paper-v1-candidate.md:20-22`), restated by the coded rule
  `closes[idx] > closes[idx-63]`
  (`src/advisorai/research/btc_shadow_log.py:165-169`). Comparing index
  `idx-63..idx` is **64 closes including the decision bar**; receipt
  verification iterates exactly that range
  (`btc_shadow_log.py:110-122`).
- The original window sentence — "at least 63 post-freeze bars before the
  first decision plus a 21-bar holding tail"
  (`btcusdt-paper-v1-candidate.md:39-41`) — is **superseded twice**:
  - Holding tail: Amendment 1 explicitly supersedes it — "holding is 1 day
    by daily re-evaluation; it was monthly-thinking residue"
    (`:96-98`). There is no 21-bar tail requirement.
  - Formation placement: Amendment 2 allows formation context from
    qualified historical bars; only decision days must be forward
    (`:131-134`). The 64 formation closes therefore do **not** eat into
    the 181 scored days.
- First signal (Amendment 2 correction): eligible closes are bars
  completing after the snapshot end 2026-09-30; the 64th such close is the
  Dec 3 bar, so the first eligible signal is **2026-12-04** (`:122-127`;
  Oct 1–Dec 3 = 31+30+3 = 64 closes). Amendment 5 corrected indexing so a
  decision date uses its own completed close (`:205-209`); the window's
  date labels are bar dates, recorded the next 01:30 run (see §3).
- Scored window (Amendment 2): "the first **181** scored decisions,
  **2026-12-04T00:00:00Z .. 2027-06-02T00:00:00Z**"
  (`:128-130`), carried unchanged in count from Amendment 1's 181
  (2027-01-20..2027-07-19, `:91-92`) when the start was corrected
  earlier by 47 days.

**181 is a preregistered count of scored decision bar-dates, not an
arithmetic consequence of 63 + 21.** No derivation of the number 181
itself appears in the approved text; it is asserted identically in
Amendments 1 and 2 and pinned as `WINDOW_DECISIONS = 181` with
`WINDOW_START/WINDOW_END` in PR #231's scorer. The inclusive arithmetic
checks out (verified 2026-12-10):

| Segment | Days |
| --- | --- |
| 2026-12-04..2026-12-31 | 28 |
| 2027-01 (31) + 2027-02 (28; 2027 is not a leap year) | 59 |
| 2027-03 (31) + 2027-04 (30) | 61 |
| 2027-05 (31) + 2027-06-01..02 | 33 |
| **Total** | **181** |

Turnover cap 60 (`:93-95`, restated `:129-130`) and the PASS rule
(`:45-50`) are separate criteria and do not change the count.

## 2. Timing rules that govern every date below

- Bar timestamps: open 00:00 UTC, close = next 00:00 UTC
  (`btc_shadow_log.py:27-35`).
- **Exclusive recording cutoff:** a decision for date D must record
  strictly before `close(D) + 24h` = D+2 00:00 UTC; at/after it the day
  is missed (`btc_shadow_log.py:38-44`; candidate Amendment 10,
  `:334-337`). Cutoff is checked **before** any signal/receipt logic
  (`btc_shadow_log.py:221-224`).
- Missed/quarantined days are recorded `abstained=True` (missed also sets
  `missed=True`), write signal 0 / no hash / no `received_through`, are
  never filled, and hold the prior position in scoring
  (`btc_shadow_log.py:245-258`; `btc_shadow_job.py:98-99,107` only
  observed fills for non-abstained dates; candidate `:283-284,338-342`).
  Quarantine is final — never rescored (`:247-248`).
- Receipts must exist for all 64 formation closes, be ≥ each bar's close
  and ≤ the record time, else quarantine (`btc_shadow_log.py:114-122`).
- Fills price at the first open **strictly after the decision's own
  record time** (`btc_shadow_log.py:144`; candidate `:308-312`). Under
  01:30-next-day recording that is the **T+2 open** relative to the
  decision bar date (`:309-318`).
- Live receipts are **segment-bulk, regenerated every run**: every
  snapshot bar gets the run's `fetched_at`, every forward bar gets the
  run's `collected_at_ms` (`.github/workflows/btc-shadow-record.yml:173,182-194`).
  They prove "in the view by this run's collection," not per-bar original
  arrival. For the daily schedule the newest bar's bulk receipt is within
  ~1.5 h of its close, which is meaningful; a backfill run cannot prove
  when a bar originally arrived — the cutoff/missed rule is what protects
  the scored set there. Recorder requires `--recorded-at-ms` as an int
  (`scripts/run_shadow_record_day.py:162,202-209`) and a single stamp is
  applied to every date in one invocation (`btc_shadow_job.py:81-92`) —
  candidate Amendment 9 notes "same-stamp consecutive days are impossible
  by construction" for genuine daily recording (`:306-307`).
- Schedule path is the only path that stamps *after* collection:
  `stamp_ms=$(date +%s%3N)` is generated in the resolve step after the
  collect/receipt steps, with `dates=yesterday`
  (`btc-shadow-record.yml:201-210`). A dispatch with explicit dates uses
  the caller-supplied `recorded_at_ms` verbatim (`:203-205`), which is
  necessarily supplied **before** the run collects anything.

## 3. Earliest verdict: 2027-06-04 is a bar date, not a verdict date — corrected to 2027-06-05

PR #231 states "earliest verdict after the last fill is observable
(~2027-06-04, T+2 fills under 01:30 recording)". Its scorer (patch 2)
extends the **valuation mark** — never the decision window — through the
latest fill a window trade requires (`_horizon()` in
`scripts/score_btc_forward.py` on PR #231), consistent with Amendment 11's
pending-fill reporting (`:358-366`). Tracing the coded timing:

1. Last decision bar **2027-06-02** completes 2027-06-03T00:00Z; the
   01:30 schedule that day records it (`dates=yesterday`), before its
   exclusive cutoff 2027-06-04T00:00Z.
2. **If 2027-06-02 trades**, its fill is the first open strictly after
   ~2027-06-03T01:30 = the **2027-06-04 open** (T+2). That fill bar
   **completes 2027-06-05T00:00Z**. During 2027-06-04 it is still forming
   and the collector drops forming bars, so no artifact on 2027-06-04 can
   contain it. The first run that receives the Jun 4 bar — and records
   the Jun 2 fill, whose receipt must be ≥ the fill bar's close and ≤ the
   fill record time (`btc_shadow_log.py:151-155`) — is the
   **2027-06-05 01:30 UTC run**. The scorer's own completeness test
   (`received >= horizon`, horizon = 2027-06-04) can only pass after that
   run produces its artifact.
3. **If 2027-06-02 does not trade**, no fill extends the horizon
   (PR #231 `_horizon` starts at `WINDOW_END`); the 2027-06-03 01:30 run
   already holds the Jun 2 bar and scoring could complete that day. This
   is conditional on the final signal and cannot be promised ex ante.

**Corrected statement: earliest guaranteed verdict is after the
2027-06-05 01:30 UTC recording run (2027-06-05), not 2027-06-04.**
2027-06-04 is the final fill *bar date* (the scorer's `mark_date` when
the final day trades); no run on 2027-06-04 can score it. The PR #231
fixture test that "scores at mark 2027-06-04" pre-generates the Jun 4 bar
in a synthetic forward segment — it proves the horizon logic given the
bar present, not that the bar is present on Jun 4. (Benchmark needs no
extra bar: both sides mark at the same mark close,
`src/advisorai/research/btc_scoring.py:121-133`.)

## 4. Audit of the proposed Dec 4–10 one-off dispatch (PR #231 owner step 2)

Proposed command dispatches `mode=live` with
`dates=2026-12-04,...,2026-12-10` and `recorded_at_ms=<now-ms>` — one
caller-supplied stamp, fixed at dispatch time, for all seven dates.
Verdicts below assume dispatch on **2026-12-10** (today; illustrative
stamp 2026-12-10T20:52Z, the audit instant). `receipt_timestamp` =
the bulk segment receipts generated *during* that run
(`btc-shadow-record.yml:188-193`); `decision_time` = the written
`recorded_at_ms`.

| Date | Exclusive cutoff | Written `recorded_at_ms` / receipts | Outcome written | Verdict |
| --- | --- | --- | --- | --- |
| 2026-12-04 | 2026-12-06T00:00Z | stamp Dec 10 ≫ cutoff; receipts (Dec 10 collect/re-fetch) never consulted — cutoff checked first | `abstained, missed=True`, signal 0, no fill | **Valid missed-record** (placeholder; never scored) |
| 2026-12-05 | 2026-12-07T00:00Z | same | same | **Valid missed-record** |
| 2026-12-06 | 2026-12-08T00:00Z | same | same | **Valid missed-record** |
| 2026-12-07 | 2026-12-09T00:00Z | same | same | **Valid missed-record** |
| 2026-12-08 | 2026-12-10T00:00Z | stamp Dec 10 evening > cutoff | same | **Valid missed-record** |
| 2026-12-09 | 2026-12-11T00:00Z | stamp Dec 10 **before** cutoff, but bulk receipts are generated minutes *after* the stamp during the run → receipt > record time | `abstained, missed=False` (late-receipt quarantine), no fill, never rescored | **Invalid as a scored decision**; honest label is quarantined (holds prior position like missed, but the reason is a dispatch-stamp artifact, not lateness). If dispatch slips to ≥2026-12-11T00:00Z it becomes a clean missed-record |
| 2026-12-10 | 2026-12-12T00:00Z | stamp Dec 10; Dec 10 bar not in view (closes Dec 11T00:00Z > stamp; forming bar dropped) → recorder returns `None` | **nothing written** (skipped, unrecorded) | **No record** — neither valid nor missed in this dispatch. Salvageable only by the 2026-12-11 01:30 schedule (stamp generated after collect → receipts ≤ stamp, before Dec 12 cutoff → genuinely scored), provided arming precedes that run |

Answers to the audit questions:

- **Real or fabricated times?** The Dec 4–8 missed records carry a real
  dispatch-time stamp, but it is *not* the time any decision was made —
  no decision was made; the record truthfully encodes "missed," which is
  exactly what Amendments 9–10 require for past-cutoff days. The stamp is
  supplied at dispatch and written minutes later, so it slightly precedes
  the actual write; immaterial for missed/quarantined rows (no fill, no
  score). For Dec 9 the same supplied stamp is **before the bulk receipts
  the run itself generates**, producing an internally inconsistent record
  the code correctly refuses to score. Supplying a *future* stamp chosen
  to beat the receipts would fabricate the decision time and is **invalid
  prospective evidence — do not do it**. An empty stamp fails outright
  (dispatch branch copies `inputs.recorded_at_ms` verbatim,
  `btc-shadow-record.yml:203-205`; the script requires an int).
- **Lookahead/contamination?** The signal formula itself is causal —
  `decide()` reads only `closes[idx]` and `closes[idx-63]`
  (`btc_shadow_log.py:165-169`) — but a Dec 10 computation for Dec 4–9
  runs over a view whose frontier is Dec 9, and the operator dispatching
  on Dec 10 has Dec 5–9 closes in hand. That is precisely the
  contamination the cutoff/receipt rules exist to exclude, and for
  Dec 4–9 they do: every such row is written abstained with signal 0 and
  no fill, and the scorer holds the prior position for abstained days
  (`btc_scoring.py:94`). No contaminated return can enter. The records
  are valid *missed/quarantine placeholders*, never valid scored
  decisions.
- **PR #231's step-2 claim** ("so 12-04..12-10 are explicitly missed") is
  therefore **inaccurate for Dec 9 (quarantined) and Dec 10 (unrecorded)**
  under a Dec 10 dispatch. It is accurate in intent for Dec 4–8.
- **Side effect worth an explicit owner OK:** the benchmark enters at the
  first open after the *first decision record in the log*, including
  abstained placeholders (`btc_scoring.py:125-130`). Writing Dec 4–9
  placeholders stamped Dec 10 sets that entry one open earlier than if
  the first record were the Dec 11 01:30 schedule row. Small, disclosed,
  and consistent with Amendment 10's text (`:342`) — but it is a
  consequence of backfilling placeholders at all.
- **Window-completeness consequence:** without placeholder rows for
  Dec 4–9 the dates stay "missing" forever (the schedule only ever
  records yesterday, `btc-shadow-record.yml:207-208`) and PR #231's
  scorer can never complete. With them, Dec 4–9 hold flat (initial
  position 0) and the window can complete on schedule. This part of the
  PR #231 plan is correct and necessary.

## 5. Already-usable prospective evidence: none scored

Checked 2026-12-10 during this audit (read-only GitHub queries; no
signals/returns computed on real post-freeze bars):

- **Arming:** `gh variable list` → empty. `SHADOW_LIVE_ARMED` is unset.
- **Live record schedule:** runs on `main` 2026-12-04 through 2026-12-10
  all `completed/failure` at the triple gate; artifact query for the
  Dec 9–10 runs returns **no artifacts**. Zero live decisions exist.
- **Dry-run schedule:** `btc-shadow-dry-run.yml` succeeded daily,
  including 2026-12-04…12-10. Its retrieved Dec 10 artifact
  (`btc-shadow-dry-run`, run 48585772540) contains only `snapshot.log`
  (pinned-hash rebuild) and an empty `dry_run.log` — **no bars, no
  receipts, no decisions, no fills**. By design it writes no records
  (`btc-shadow-dry-run.yml:14-15`). Even with bars present it could not
  become decision evidence retroactively (no decision-time stamps;
  cutoffs for Dec 4–9 have passed). Usable only as collection-health
  evidence.
- **Rehearsal path:** deterministic March-2024 fixture with fixed
  synthetic receipts (`scripts/run_shadow_record_day.py:35-47,87-102`).
  Fixture/Testnet prices are never performance evidence (candidate
  `:5-6`); rehearsal success proves plumbing only.
- **Local state:** no `/tmp/shadow-state`, `/tmp/btc-forward`, or
  `/tmp/btcusdt-snapshot` directories present in this environment.

**Conclusion: usable prospective (scored) evidence today = none.**
The earliest scored decision available under the current design is
2026-12-10's bar, via the 2026-12-11 01:30 schedule if armed in time.

## 6. Recommendations (owner decisions; this audit arms nothing)

1. Correct PR #231's timeline sentence: earliest guaranteed verdict
   **2027-06-05** (after that day's 01:30 run), with 2027-06-04 named as
   the final fill bar date; note the conditional 2027-06-03 case.
2. Amend PR #231 owner step 2 per §4: dispatch `dates=2026-12-04..2026-12-09`
   (Dec 10 in the same dispatch is harmlessly skipped) with the stamp set
   to the true dispatch instant — never a future stamp. Expect Dec 4–8
   missed, Dec 9 quarantined (or missed if dispatched ≥ Dec 11T00:00Z),
   and Dec 10 scored by the next 01:30 schedule. Accept the §4 benchmark
   -entry side effect explicitly.
3. Longer term (separate reviewed change, not this audit): generate the
   dispatch stamp after collection like the schedule path does, so a
   same-day dispatch is not structurally quarantined by receipts the run
   has not generated yet at dispatch time.
4. P06 stays **OPEN**. No row flips. First scorable window still needs
   all 181 dates recorded (missed placeholders included) plus fill
   observability per §3.
