# Owner decision packet — 2026-12-31

Status: **owner-only decisions and actions.** Nothing in this packet is
executed by agents; no secret value appears here. Each item lists the
exact procedure and what it unlocks. Related packets:
`docs/runbooks/provider-credential-packets-2026-12-11.md` (Google /
OpenCode keys), `docs/runbooks/credential-scopes.md` (scope names),
`docs/runbooks/rclone-archive-qualification.md` (archive root
qualification), `docs/evidence/storage-backend-eval-2026-12-29.md`
(cold-backend evaluation).

Standing rules: secrets live only in the operator inventory
(`/mnt/c/projects/advisorai-v3/secrets.env`, parsed — never `source`d) and
are read through `CredentialResolver` one scope per process, fail-closed.
Never paste a key into chat, a PR, a shell command line, or a commit.

| # | Decision | Cost | Unlocks |
|---|---|---|---|
| 1 | Arm P06 live forward-shadow recording (`SHADOW_LIVE_ARMED=true`) | $0 (public data) | Daily BTCUSDT forward-shadow evidence chain; P06 needs the preregistered 181 scored decisions (2026-12-04..2027-06-02; earliest verdict 2027-06-05) |
| 2 | IBKR paper account + `IBKR_PAPER` connection names | $0 (paper account) | I8 equity/options paper qualification; P08 paper session end-to-end |
| 3 | GPU hold release after cooling/power check (remove `~/.config/advisorai/gpu-bench.disabled`) | $0 | Kronos GPU real-market bench (blocked evidence #340), I4 GPU lease/lazy cycle, closed todo item |
| 4 | Rotate `BEA_API_KEY` (old key compromised) | $0 | BEA direct macro data in I5 |
| 5 | `FRED_API_KEY` (and optional `ALFRED_API_KEY`) | $0 free registration | I5 macro series + ALFRED vintage PIT data; I5 closes |
| 6 | Optional: `GOOGLE_API_KEY` free-tier and/or `OPENCODE_API_KEY` (registry first) | $0 | Direct Google route configurable; OpenCode candidate qualification |
| 7 | rclone-crypt real qualification re-run (Provider B raw listing) | $0 | COLD tier NOT QUALIFIED → QUALIFIED; enables real archival |
| 8 | Spool compaction `--apply` on the live spool | $0 | Reclaims ~94% of sealed spool bytes; mitigates ≈18 GiB/day growth on a 14 GiB-free `C:` |
| 9 | State-root / disk placement decision (`C:` 14 GiB free vs `/tmp` 726 GiB free) | hardware or config | 100 GiB HOT/WARM budget placement |
| 10 | Authorize S14 retention executor (future slice) | — | Destructive eviction of archived+sealed partitions (planner exists; executor deliberately unimplemented) |

---

## 1. P06 forward-shadow arming (owner-only)

The scheduled workflow `.github/workflows/btc-shadow-record.yml` runs live
recording triple-gated: default branch + repo variable
`SHADOW_LIVE_ARMED == "true"` + `--allow-live`. While unset, the 01:30 UTC
daily schedule shows a **red run by design** (`live recording is not
armed (SHADOW_LIVE_ARMED != true)`); the rehearsal job is skipped.

Procedure:
1. GitHub repo → Settings → Secrets and variables → Actions → Variables →
   new repository variable `SHADOW_LIVE_ARMED` = `true`.
2. First live record must start a fresh chain (a rehearsal success must
   never seed the live chain): Actions → *BTCUSDT forward-shadow recording*
   → Run workflow → `mode=live`, `fresh_start=true`.
3. Subsequent days accrue automatically on the 01:30 UTC schedule.

Unlocks: P06 (currently OPEN, NOT READY) forward evidence from the arm
date onward. No backdating: missed dates remain recorded-missing
placeholders. Acceptance requires the preregistered 181 scored decisions
(2026-12-04..2027-06-02 inclusive) with earliest verdict 2027-06-05 —
see `AdvisorAI_Paper_Readiness_Tracker.md` (P06) and
`docs/plans/p06-owner-arming-packet.md` for the exact sequence and
verification commands. Note: un-arming restores the loud red schedule.

## 2. IBKR paper account (owner-only)

Credential scope: `IBKR_PAPER` resolves exactly four connection names —
`IBKR_PAPER_HOST`, `IBKR_PAPER_PORT`, `IBKR_PAPER_CLIENT_ID`,
`IBKR_PAPER_MODE` (no username/password names; profile validation refuses
others). Add them to `secrets.env` **after** the paper account exists.

Unlocks: I8 equity/options paper qualification and the P08 paper session
(real paper account remains owner-only; paper/testnet posture unchanged).

## 3. GPU safety hold release (owner-only)

Record: `docs/evidence/kronos-real-bench-2026-12-13.md` (status
`blocked_gpu_safety_hold`: GPU bench aborted before completion after
repeated unexpected power-offs coinciding with GPU benchmarks; no numbers
fabricated) and the work-log hold entries (`docs/paper-v1-work-log.md`,
`~/.config/advisorai/gpu-bench.disabled`). While the hold file exists,
agents run CPU-only serial workloads; the inventory row I4-GPULEASE
(`docs/evidence/roadmap-gaps-inventory-2026-12-29.md`) records the
owner-only release path.

Procedure: owner completes the physical cooling/power-delivery check, then
deletes `~/.config/advisorai/gpu-bench.disabled` on the workstation.

Unlocks: Kronos real-market GPU bench (staged, `blocked_gpu_safety_hold`,
#340), I4 GPU lease/lazy-load 3-cycle proof, and the last open ATT13 todo.

## 4. BEA key rotation

`BEA_API_KEY` (scope `BEA_PUBLIC_DATA`) — the previously exposed key is
compromised and must not be reused. Owner issues a replacement through the
BEA account, writes it to `secrets.env` under that exact name, and revokes
the old key at BEA.

Unlocks: BEA direct macro data (I5 macro leg).

## 5. FRED / ALFRED keys

Free registration at the St. Louis Fed. Names: `FRED_API_KEY` and
`ALFRED_API_KEY` (known names, unregistered). FRED/ALFRED are not visible
to BEA/BLS/EIA scopes; separate scopes apply.

Unlocks: I5 macro data and point-in-time vintage series (I5's remaining
key-blocked leg).

## 6. Optional provider keys

See `docs/runbooks/provider-credential-packets-2026-12-11.md` for exact
steps (Google AI Studio free-tier key `GOOGLE_API_KEY` — do not enable
billing; OpenCode: registry change first, key second,
`OPENCODE_API_KEY` in scope `opencode_console`). Both optional; nothing
else is blocked on them.

## 7. rclone-crypt real qualification re-run (Provider B raw listing)

Record: the one measured failure is the **Provider B raw-layer recursive
listing** (`rclone lsf --recursive` on the raw remote returned a sanitized
provider command failure); crypt upload/restore/hash and all failure
drills passed on both providers. COLD archive gate stays
`NOT QUALIFIED` until a fresh passing root exists.

Procedure (owner, on the workstation that holds `ARCHIVE_RCLONE` scope
values `RCLONE_CONFIG`, `RCLONE_CONFIG_PASS`, `RCLONE_REMOTE_A/_B`,
`RCLONE_CRYPT_REMOTE_A/_B`):
1. Land the bounded shallow-listing variant (S13 slice) if not already on
   main; it keeps the same opaque-object/no-plaintext assertions.
2. Run the explicit qualification with the shallow raw-listing fallback:
   `scripts/qualify_rclone_archive.py --real --raw-listing-mode shallow`
   from an environment that resolves the `ARCHIVE_RCLONE` scope
   (recursive `rclone lsf --recursive` remains the default and is what
   failed on Provider B raw; shallow is the explicit bounded fallback).
3. Fresh immutable root evidence is required; no gate credit from the
   earlier partial run.

Unlocks: COLD archive qualification; real transfer-queue runs (S9) against
production data; two-provider irreplaceable-data archival.

## 8. Spool compaction `--apply` authorization

`scripts/compact_spool.py` (S6) is dry-run by default. Real apply on the
live spool removes sealed source files **after** archive write + fsync +
re-verification (archive is the rollback). Measured dry-run on the real
spool (bounded S6 dry-run, 2026-12-29, #435, `--max-files 120`): 120
eligible sealed files (599,944,169 B ≈ 599.9 MB) in 28 groups, measured
gzip ratio 0.057032 on the 5 largest sampled files, projected reclaimable
565,728,357 B (94.3% of the sampled bytes; zstandard is not in the lock, so
gzip is used). Extrapolation, labelled as such: at the same ratio the full
15.65 GB spool measured by S5 projects to ≈14.8 GB reclaimable — a fresh
full dry-run must precede apply.

Procedure: inspect the dry-run report (`scripts/compact_spool.py`, no
flags), then confirm to agents that apply on the live spool is authorized
(agents will run apply with the sealed-age guard, never on appendable
files). `C:` is at 14 GiB free; projected ≈18 GiB/day collection growth
makes this the single largest disk-relief lever.

Unlocks: immediate local disk relief; reduces pressure on the 100 GiB
budget. (Dedup S5 found content-unique copies — reclaimable 0.)

## 9. State-root / disk placement decision

Measured (2026-12-29, S0): `C:\` 925 GiB total / 14 GiB free (99%),
`/tmp` (separate `/dev/sdd`) 1007 GiB total / 726 GiB free. The 100 GiB
HOT/WARM budget (S1 default) does not fit on `C:` today.

Owner options: (a) set `ADVISORAI_STATE_DIR` to a path under the
`/dev/sdd` filesystem; (b) free space on `C:`; (c) reduce budgets to fit
measured working set. S1 budgets/refusals already work; only placement
and defaults wait on this decision.

## 10. S14 retention executor authorization

`scripts/storage_retention.py` (S14) is a **dry-run planner**: no unlink
code path exists; `executor_authorized=True` raises. Defaults retain
everything except spool sealed >30 days and archived (≥2 verified
providers for irreplaceable entries). Destructive eviction of archived,
sealed, unpinned partitions requires explicit owner authorization and a
separate implementation slice.
