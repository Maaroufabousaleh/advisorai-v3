# I9 OS-kill/restart leg — 2026-12-29 (synthetic rehearsal, preparation only)

Roadmap gap **I9-OSKILL** (rank #1 CPU item in
`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`; roadmap I9 test 3 /
stage-4–5 follow-up). This leg adds the real OS-level fault the earlier
legs lacked: stage 4 proved an in-process interruption between sizing and
submit, stage 5 proved a virtual T+3h data fault — neither killed the
process. Here a child process running the production owner application is
SIGKILLed mid-run and restarted against the same durable ledger.

**Honest scope.** Synthetic virtual-clock rehearsal on the deterministic
local fixture lane (`SYNTHETIC_VIRTUAL_CLOCK_NOT_REAL_DURATION` lineage),
local simulated paper venue only — no credentials, no network, no real or
testnet venue. This is preparation for I9 test 3 and P09; it does **not**
close I9 test 3 (venue outage, ambiguous ACK, duplicate venue fill, and
stale-source classes remain), I9 test 1 (no real-duration session), or any
PAPER-V1 row. No board/tracker status changes.

## What ran

- Child runner: `scripts/run_i9_oskill_child.py` — the exact stage-5
  construction (`PaperOwnerApplication` + supervisor lock, scheduler,
  `PaperRuntime`, RiskKernel/OMS, simulated venue, fixture data lane) driven
  by a `VirtualSessionClock` whose scheduler wait sleeps a short real delay
  (1.0s first leg / 0.25s restart) so the kill lands mid-run. Virtual
  cutoffs, checkpoints, and hashes are identical to the in-process harness.
- Test: `tests/native_delivery/test_i9_oskill_restart.py` —
  `PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i9_oskill_restart.py -q`
  (base `origin/main@8c387b6`; local venv interpreter on this WSL box).
  Child environment: `CUDA_VISIBLE_DEVICES="" OMP/MKL/OPENBLAS_NUM_THREADS=1`,
  `nice -n 15`, state under a temp dir.
- Kill: parent polls the ledger until ≥3 durable `session_checkpoint`
  events exist, verifies the target is its own child (`pgid == pid` and
  `/proc/<pid>/cmdline` names the child script; pid values are not recorded
  in evidence), then `killpg(pgid, SIGKILL)` — only ever its own spawned
  process group.
- Restart: the same child command against the same DB/state dir.

## Result (machine-readable detail: `i9-oskill-restart-2026-12-29.json`)

- Killed child exit: `-9` (SIGKILL). Restarted child exit: `0`, end record
  `outcome=clean`, `reconciliation_state=reconciled`, `leases_released=true`,
  `open_orders=[]`.
- Killed session: `session_started` with **no** `session_ended` pre-kill,
  and the restart never fabricated one for it. Restart classification:
  `crash_recovery`, recovery mode `recovery`, prior session = killed session.
- Append-only proof: in every ledger namespace the pre-kill ordered event
  list (event id, type, idempotency key, payload SHA-256) is an exact
  prefix of the post-restart list. Zero duplicate idempotency keys and zero
  duplicate event ids post-restart. SQLite `integrity_check = ok`.
- No duplicates: 1 order created and 1 venue fill pre-kill; post-restart
  still exactly 1 distinct order and 1 distinct fill (zero resubmissions,
  zero duplicate fills).
- Hash continuity: all 10 `session_checkpoint` hashes (3 pre-kill + 7
  post-restart) recompute via `SessionCheckpointHash` over their recorded
  ledger offsets/artifacts/watermarks/code+config hashes; cutoffs strictly
  increase T+0h…T+9h with no repeats (restart resumed at the first cutoff
  after the last durable checkpoint, T+3h); per-namespace ledger offsets
  never regress along the checkpoint sequence.
- In-flight safety: the kill landed after checkpoint 3 committed and before
  cycle 4 — every pre-kill payload parses, so work at kill time is either
  durably recorded or absent; no partial rows (SQLite WAL + `FULL` sync +
  single-row append transactions).
- Timing: evidence leg total 35.6s wall on this box, dominated by two
  interpreter/import startups from `/mnt/c` (~15s each); in-session work is
  seconds. The CI test carries a 45s-per-leg timeout and a 55s wall assert.

## Reproduce

```bash
PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i9_oskill_restart.py -q
```

## Still missing (unchanged)

I9 test 3 remainder (venue outage, ambiguous ACK, duplicate venue fill,
stale-source injection), the pinned real-duration owner session (I9 test 1),
and the integrated-release fault proof (P09, owner-gated). Live LLM council
and I8 venue profiles are untouched by this leg.
