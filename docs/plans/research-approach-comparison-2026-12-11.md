# Research-approach comparison: manual/deterministic vs Hermes autoresearch vs RD-Agent (2026-12-11)

**Status: comparison memo only — no new campaign executed, no promotion.**
Approaches: **A** = manual/deterministic preregistered baselines (#276);
**B** = Hermes-driven autoresearch campaign 1 (#314, loop from #304);
**C** = RD-Agent = **DEFERRED** (no run in this comparison; §4).
Both A and B ran on the same frozen #276 harness/accounting
(weekly signals, next-open, 5 bps, dev folds 2016–2022, 105 present-day
tickers, HIGH survivorship bias carried; 2023+ CONSUMED/VIEWED, never read).
Metrics follow directive §6: distinct hypotheses, valid-implementation
rate, completion, wall, calls, cost, reproducibility, candidate quality
vs baselines. Figures below are measured/transcribed from the cited
evidence, not re-run here.

## 1. Measured table

| Metric | A — manual/deterministic (#276) | B — Hermes autoresearch campaign 1 (#314) | C — RD-Agent |
|---|---|---|---|
| Source | PR #276, merge `2d1602d37a49675451f15a4e7bc010216c245d62`; `docs/plans/simple-baselines-results-2026-12-11.md` | PR #314, merge `77af92db8485b9dbaf695f822035a2414028806c`; `docs/evidence/autoresearch-campaign1-2026-12-11.md` (+JSON) | **No run** — DEFERRED (§4) |
| Trials attempted | 4 signals (`mom12_1`, `rev21`, `mom63`, `lowvol60`) | 9 trials (cap 12) | — |
| Distinct hypotheses | 4 (one per signal family) | 3 evaluated, all one family (vol-scaled momentum horizons); 4 families preregistered, reversal only as blend component, low-vol/liquidity **untested, not falsified** | — |
| Valid-implementation / evaluated rate | 4/4 evaluated (100%) | **3/9 evaluated (33%)**: T2, T3, T7; T7 degenerate (IC None). 6/9 generation-side crashes (§2) | — |
| Completion | Complete: pooled + per-fold results for all 4; deterministic rerun reproduced pooled lines exactly | Complete *as a campaign* (stopped on `call_budget`, loop accounting); 0 keeps, incumbent unchanged; every trial incl. crashes persisted (registry factor/experiment 0→9, JSONL 9 lines) | — |
| Best candidate quality | Best `mom12_1`: pooled rank IC **+0.0179**, net +417.42%, 5/7 folds vs EW — **FAIL** #276 gate (IC ≥0.02 leg; fold leg passed). Others: rev21 +0.0087, mom63 +0.0034, lowvol60 −0.0127 (all FAIL) | Best evaluated T3 (vol-scaled smoothed 12–3m momentum + reversal blend): IC **0.01859**, net +447.44%, 4/7 folds — **discard**: below trial-adjusted floor 0.033 and below incumbent+0.005 (0.0229). T2 IC 0.01413; T7 IC None | — |
| vs baselines | EW BH +281.36% net; SPY BH +124.83% (reference). mom12_1 beat EW in 5/7 folds | Incumbent `mom12_1` re-evaluated IC 0.01785 / +417.42% / 5-of-7 (matches #276). T3 IC +0.0007 above incumbent — far under the +0.005 min-delta; weaker folds (4/7) | — |
| Wall | Local deterministic numpy run; **no wall time recorded** in #276 evidence (not invented here) | **1326 s** of 1800 s cap | — |
| Model/API calls | 0 (no model calls; local code only) | Loop accounting **37/40**; observed at proxy **16/40** (reconciliation in §2); per-generation hard kill (5) never fired | — |
| Cash cost | **$0** (local) | **$0** (single `openrouter/meta/muse-ember-1.1:free` alias; usage cost 0.0 where reported) | — |
| Reproducibility | Deterministic rerun reproduced pooled lines exactly (after logged deviations D1–D3, preregistered) | Trial records hash-/registry-persisted and complete, but **generation is stochastic**: no byte-identical regeneration claimed. Incumbent re-evaluation matched #276 (0.01785 ≈ 0.0179) | — |
| Gate comparability | #276 gate: pooled IC ≥0.02 AND fold-majority vs EW | Stricter campaign keep gate: IC ≥ 0.03+0.001×trial AND ≥ incumbent+0.005 AND net > EW AND folds ≥4/7. "FAIL" verdicts are therefore **not on identical thresholds** — compare ICs/nets, not just pass/fail | — |

## 2. B failure accounting (measured, #314 / NR-2026-12-11-12)

6 of 9 trials died generation-side, before evaluation:

- **2× dunder AST rejection** (T0, T1): Hermes emitted `idx.__index__()`,
  forbidden by the candidate AST allowlist.
- **3× artifact missing** (T4–T6): Hermes exited 0,
  `completed=false`, no `candidate.py` written.
- **1× relay startup failure** (T8): host loopback relay never published
  the UDS (`uds_not_ready`); Hermes never launched (0 proxy posts).

Call-accounting gap, stated plainly: the #304 loop charges the
per-generation expected cap (5) for every generator-side failure, so
loop calls (37) exceed observed proxy posts (16). Both accountings were
within the 40 cap; the loop stopped on its conservative charge. The
conservative charge is safe but wasteful: most of B's call budget was
burned on failures, not evaluations.

Isolation held throughout B: generation via #303 isolated-netns relay
pattern (bwrap `--unshare-all`, no `--share-net`; declared deviation from
#304 share-net wiring), candidates only in the bwrap no-net runner,
2023+ never read, secret-scan clean. A's posture is simpler (local
numpy, manifest-verified provider, fail-closed).

## 3. Verdict

- **B is unproven vs A on candidate quality.** B's best evaluated
  candidate (T3, IC 0.01859) sits a hair above A's best (0.0179) and
  under every keep leg that matters; no keep, no incumbent replacement.
  On quality-per-evaluated-trial, A (4/4 evaluated, best IC 0.0179) is
  not beaten by B (3/9 evaluated, best IC 0.01859).
- **B's demonstrated value is automation throughput + failure
  accounting**, not alpha discovery: unattended generation→sandbox→eval
  with hard trial/call/wall/$0 budgets respected, and every crash logged
  as a first-class trial (registry + JSONL + NR-12) instead of vanishing.
  That accounting is what makes the comparison above possible at all.
- **Neither approach produced a promotable signal** on this viewed,
  survivorship-biased window. Reversal/low-vol/liquidity families remain
  untested under B, not falsified.

### Next leverage (in order)

1. **Generator-interface fix** — the binding constraint in campaign 1:
   (a) show the validator's forbidden constructs (dunders) in the
   generation prompt; (b) enforce the artifact contract with a bounded
   retry on artifact-missing *inside the same trial's call cap*
   (and charge observed calls, or reconcile both accountings in the
   preregistration); (c) harden relay startup (T8 class).
2. **Campaign 2 under a new preregistration** (never tune campaign 1):
   same frozen harness, generator fix above, families that went
   untested (reversal, low-vol, liquidity-conditioned) explicitly
   scheduled, closes-only interface limit either accepted or widened
   *in the preregistration*, not mid-run.
3. Only after (1)–(2): revisit whether B's valid-implementation rate and
   distinct-hypothesis yield actually exceed A's manual rate.

## 4. C — RD-Agent: DEFERRED (no run)

Decision trail: RD-Agent DEFER stands from the I7 spike
(NR-2026-12-10-06, #260: core loop needs credentialed LLM, 1.6 GiB,
version skew; credential-free evaluators merely matched the manual
loop), reaffirmed by the bounded credentialed trial #296 (plumbing PASS
at $0; discovery **tied** manual exactly — ma20 rediscovery,
IC 0.1147 — at 391.7 s child wall vs 6.0 s manual, ~65×; two
negative-IC proposals still received `final_decision=True`, i.e.
RD-Agent acceptance judges implementation, not alpha). The adapted
autoresearch loop (#304) was built instead; C is not part of this
comparison and no RD-Agent run is claimed here.

**Evidence that would justify running C** (all required, measured on the
same frozen harness/budgets as A/B):

1. The generator/acceptance defects above fixed or circumvented —
   specifically an acceptance signal that rejects negative-IC proposals
   (alpha-aware gate), not implementation-only acceptance.
2. A **distinct-hypothesis yield gap**: RD-Agent produces evaluated,
   distinct hypotheses (not rediscoveries of manual signals like ma20)
   at a rate B's campaign 1 did not — i.e. generator crash/artifact
   failures materially below B's 6/9, with families beyond
   vol-scaled momentum actually evaluated.
3. That yield delivered within comparable wall/call/$0 budgets
   (not ~65× manual wall for a tie), under a preregistration committed
   before the run.

Absent (1)–(3), C stays deferred; B's generator fix (§3) is the cheaper
next lever because its failure modes are already measured.

## 5. Sources

- A: #276 (`2d1602d3…`); `docs/plans/simple-baselines-preregistration-2026-12-11.md`,
  `docs/plans/simple-baselines-results-2026-12-11.md` (NR-2026-12-11-10).
- B: #304 loop (`b696dba7…`), #314 (`77af92db…`);
  `docs/plans/autoresearch-campaign1-preregistration-2026-12-11.md` (commit
  `21658a0`, pre-trial), `docs/evidence/autoresearch-campaign1-2026-12-11.md`,
  NR-2026-12-11-12 in `docs/plans/negative-results-log.md`.
- C: #260 / NR-2026-12-10-06; #296 bounded trial
  (`docs/plans/rdagent-trial-verdict-2026-12-11.md`).
- Method memo: `docs/plans/autoresearch-evaluation-2026-12-11.md`.

No new campaign was executed for this comparison.
