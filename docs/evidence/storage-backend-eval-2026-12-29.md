# Telegram-backed storage evaluation — optional encrypted COLD backend?

Date: 2026-12-29 · Base: `origin/main` @ `a64cee6` (Merge PR #429) · Worktree `/tmp/omp-storage-eval`, branch `omp/storage-backend-eval`
Method: read-only GitHub/API/docs inspection and primary-source Telegram terms/limits. **No account was created, nothing was installed, and nothing was uploaded.** Repository facts are as observed 2026-12-29 (GitHub API + raw files at `main`); release/commit pins are cited so the observation is reproducible.

## Recommendation (summary)

| Candidate | Verdict for AdvisorAI COLD tier | One-line reason |
|---|---|---|
| Current path: stock `rclone crypt` over two conventional providers | **Remain the primary (only) cold path — still `NOT QUALIFIED`** | Best security/recovery/license properties of the set; its open failure is a specific Provider B raw-listing defect, not a tool defect (§2). No Telegram option scores above it or passes the hard gates (§7). |
| Telegram Drive (`caamer20/Telegram-Drive`) | **REJECT for the cold path** | GUI-first desktop app with unaudited-beta encryption as an opt-in; requires the running Tauri app (loopback REST/WebDAV) as a permanent dependency; bespoke TDENC2 format; GPL-3.0; Rust/Tauri stack alien to this Python codebase. |
| Teldrive (`tgdrive/teldrive`) + `tgdrive/rclone` fork | **WATCH — do not adopt now** | The only genuinely headless/automatable candidate (server + HTTP API + rclone-shaped fork), but recovery is inseparable from its PostgreSQL catalogue, its server repo carries no license file, encryption is optional and server-side (with a plaintext disk-cache caveat), and the sample config ships Telegram's own shared `api_id`/`api_hash`. Revisit only through the qualification plan in §8 if the owner explicitly wants a Telegram copy. |
| `rclone-telegram` (`ismailbenhallam/rclone-telegram`, the origin; `bobsne-tele/rclone-telegram` is a 0★ fork of it) | **WATCH (immature)** | Architecturally the cleanest fit — a direct MTProto backend for a full rclone binary, so stock `rclone crypt` could layer on top unchanged — but only 10 stars, a self-described experimental non-archival project, and no adoption evidence. |
| Telegram (any tool) as a *sole* or *primary* copy | **REJECT unconditionally** | Single platform/account failure domain, discretionary flood/ban enforcement, and no contractual storage guarantee. At most, Telegram could ever hold an *additional* copy of already-encrypted bundles (§8). |

No candidate passes all five hard gates for adoption (§7.2). The scored comparison (§7.1) ranks the current rclone-crypt path first by a wide margin.

---

## 1. Scope and evaluation criteria

Question: should AdvisorAI adopt a Telegram-backed store as an **optional encrypted COLD backend** alongside (not instead of) the existing `ArchiveBackend` port, given the tiered-storage slices defined in the storage inventory (#430, `docs/evidence/storage-lifecycle-inventory-2026-12-29.md` on branch `omp/storage-inventory`)?

Criteria, per the assignment: reliability; maintainability (commits/releases/issues); security model (is encryption client-side? which keys? what is encrypted? what metadata leaks?); automation support (CLI/API, resumable/chunked transfers, headless operation); resource usage; provider terms (Telegram ToS for storage use, ~2 GB/file limits, rate limits, account-ban risk); license; language/stack fit; and **recovery without the tool** (can the data be decrypted and reassembled with an independent implementation?).

## 2. Current path and Provider B failure context (from storage inventory #430)

The existing boundary is small and deliberately boring:

- Port: `ArchiveBackend` protocol (`src/advisorai/ports.py:1026-1035`) — `put(key, payload) -> ArchiveObject`, `get(key) -> bytes`, `verify(obj) -> bool`; `ArchiveObject{key, content_hash(64-hex), size_bytes, encrypted}`.
- Adapter: `RcloneCryptBackend` (`src/advisorai/archive/rclone.py:215`) — stock `rclone copyto` up/down via temp files, scoped credentials from exactly the `ARCHIVE_RCLONE` scope, sanitized failure taxonomy, SHA-256 verified on put/get/verify.
- Automation: `ArchiveAutomation` (`src/advisorai/expansion/archive.py`) requires **≥2 distinct providers**, all uploads and restores verified, before it reports success.
- Config posture: `storage.archive: manual_tested_rclone_crypt` (`configs/v3_core.yaml:49`). **Zero production callers** — qualification script and tests only (inventory §1.1).

Provider B record (inventory §1.2; runbook `docs/runbooks/rclone-archive-qualification.md`, "Latest measured state"): fresh controlled run `20260810T152950.120379Z` — independent Provider A **and** B crypt upload/restore passed, three-way SHA-256 equality passed, all failure drills passed, Provider A raw-layer enumeration passed. **Provider B raw-layer *recursive* enumeration (`rclone lsf --recursive`) returned a sanitized provider command failure**; precise provider-side cause unrecorded by design. Root quarantined, gate `EXTERNALLY MEASURED / PARTIAL / NOT QUALIFIED`, archive gate **closed**. The prescribed next step is inventory slice S13: diagnose the raw listing (bounded/shallow variant), then a fresh explicit `--real` qualification. The failure is narrow: the *raw-layer backing check* for one provider — not upload, encryption, restore, or hashing on either.

Why this matters here: a Telegram candidate does not fix S13. It would arrive as a *third* path with a weaker recovery story (§7.2) while the two-provider rclone-crypt gate remains unclosed. Nothing below waives, replaces, or re-describes that failure.

## 3. Provider ground truth: Telegram terms, limits, enforcement (primary sources)

Read 2026-12-29: Telegram ToS (`telegram.org/tos`), Telegram API ToS (`core.telegram.org/api/terms`), MTProto file-upload docs (`core.telegram.org/api/files`, `/api/config`), Premium FAQ (`telegram.org/faq_premium`).

- **"Unlimited cloud storage, 2 GB file uploads"** is Telegram's own free-tier description (ToS, Premium section preamble). Premium raises uploads to **4 GB**. There is no fixed total-quota statement — and no storage SLA, retention guarantee, or durability commitment anywhere in the ToS.
- The general ToS prohibition list (spam/scam, violence promotion, illegal pornography on public channels, illegal-in-majority-of-countries activity) does **not** name private file storage. Storing files in Saved Messages is therefore not *expressly* prohibited — but it is also not a *promised* use: the service is a messenger, the storage is described as a feature of the messenger, and Premium §7.1 expressly reserves removing services "for legal or technical reasons."
- **API ToS duties that bind any tool we run:** obtain your **own** `api_id` (§2.1); follow the MTProto security guidelines (§1.1); no actions on behalf of the user without knowledge/consent (§1.4); breach → notice → **10 days** to fix → API access discontinued and app-store removal pursued (§4.2).
- **Rate limiting is mechanical, not negotiable:** uploads are split into ≤512 KiB parts (`upload_max_fileparts_*` config); excess draws `FLOOD_WAIT_X` (RPC 420) and, for downloads by non-Premium accounts, `FLOOD_PREMIUM_WAIT_X`. Any bulk cold-storage workload lives or dies by Telegram's flood heuristics, which are opaque and account-history-dependent.
- **Ban/loss risk is contractual:** Premium §4.1 — non-compliance "may result in a temporary or a permanent ban"; §4.2 — unilateral termination rights. Account loss = total loss of that copy, with no compensation.
- Both candidate projects say the quiet part aloud: Teldrive's README ("Accounts and stored files can become unavailable; keep independent backups") and Telegram Drive's README ("Keep an independent backup of important files").

Scale check against inventory §2: continuous collection writes ≈18 GiB/day. Even at the 2 GB ceiling that is ≥9 full-size objects/day plus thousands of part uploads — precisely the traffic shape flood control exists to stop. A Telegram tier could absorb infrequent sealed-partition bundles; it cannot absorb the spool growth curve.

## 4. Candidate A — Telegram Drive (`caamer20/Telegram-Drive`)

Tauri desktop app (Rust 4.3 MB + TypeScript/React 2.5 MB), **GPL-3.0**, created 2026-01-23, 6,360 stars / 940 forks, pushed 2026-12-22, latest release **v4.7.2 (2026-12-23)**, releases roughly weekly through December 2026 (v4.6.0 12-12, v4.7.0 12-20, v4.7.2 12-23), 22 release assets. `has_issues=true` yet **0 open issues** — unusual for a 6.4k-star project; treat issue-tracker health as unverifiable from counts alone.

**Storage model.** Saved Messages is the home location; user channels present as folders. Direct MTProto via the user's own `api_id`/`api_hash` (created at my.telegram.org — API-ToS §2.1 compliant by construction); `api_hash` held in the OS credential manager/Keystore.

**Security model — TDENC2 (optional, off by default).** Standard uploads store plaintext in Telegram. Opt-in TDENC2 encrypts locally before transfer: streaming **XChaCha20-Poly1305**, 1 MiB writer chunks, random 24-byte nonce prefix per file, per-file DEK wrapped in 104-byte key slots — vault slot (HKDF-SHA-256 from the vault master key), per-file passphrase slot (**Argon2id**, 64 MiB/3 iters), recovery slot — header HMAC-SHA-256, and a final record binding chunk count, length, and **SHA-256 of the plaintext**. Optional authenticated metadata blob (original filename, MIME, Folder-Sync path) — *when enabled*. Telegram still observes account, destination chat/channel, timing, and ciphertext size. The frozen-format spec (`Docs/TDENC2_FORMAT.md`) is unusually complete (byte layout, AAD constructions, reader bounds, test vectors with checksums), and the recovery drill (`Docs/ENCRYPTION_RECOVERY_DRILL.md`) is a genuine offline-restorable procedure. **But the project states it plainly: "not received an independent security audit… not a substitute for a tested backup strategy,"** and live-Telegram acceptance of interrupted-upload continuation is recorded as UNRUN. Vault material, session, queues and sync state live in local app directories; losing vault passphrase + recovery bundle is documented as permanent loss.

**Automation.** GUI-first. Durable upload/download queues with pause/resume/retry, flood-wait handling, strict-order mode; interrupted encrypted uploads resume by re-authenticating the original header and skipping acknowledged 512 KiB Telegram parts. Programmatic surface is a **loopback-only REST API** (`127.0.0.1:8550`, disabled by default, generated key stored hashed) and **WebDAV** (`127.0.0.1:8551`, read-only by default) — both served *by the running desktop app*, plus an optional `td` CLI that talks to that REST API (linked as `cli/README.md`; not present at that path on `main` at inspection). There is no headless daemon mode: unattended cold archival would mean keeping a tray GUI alive as a service boundary. Object cap is exactly **2,000,000,000 bytes** (less for encrypted payloads after envelope overhead); Desktop 4.6.0 added **TDMP1 splitting** for larger *manual* uploads — Folder Sync retained the per-file limit at inspection.

**Recovery without the tool.** Possible in principle — the spec plus vectors are enough to write an independent TDENC2 reader (the final-record SHA-256 makes verification self-checking) — but it is *our* bespoke reader to write, test, and maintain, against an unaudited beta format. No stock tool reads TDENC2.

**Fit.** GPL-3.0 (distribution copyleft; internal unattended use is the fact pattern to avoid), Rust/Tauri/React vs this repo's Python, and a permanent GUI-process dependency in the archive path. The `ArchiveBackend` port could be implemented over its REST API, but that makes a desktop app a production storage dependency.

## 5. Candidate B — Teldrive (`tgdrive/teldrive`) + fork (`tgdrive/rclone`)

Self-hosted server: Go backend (1.66 MB) + TypeScript UI (1.86 MB), **requires PostgreSQL**, Docker/Podman or binaries, embedded web UI and HTTP API. Created 2023-03-23, 3,323 stars / 486 forks, 2 open issues, pushed 2026-12-27, latest release **2.0.21 (2026-12-25)** with weekly December releases (2.0.20 12-22). `tgdrive/rclone` is a full rclone fork (MIT, v1.76.1 2026-12-12, 124 stars) carrying the `teldrive` backend; **stock rclone has no Telegram/Teldrive backend** (verified: `rclone.org/teldrive/` → 404, upstream `backend/teldrive/` absent) — Teldrive's own docs warn stock rclone fails with `unknown backend "teldrive"`.

**Storage model.** Payloads split into ≤2 GB Telegram parts in channels (randomized part names available; `channel-part-limit` default 500,000); **all metadata — names, hashes, part maps, sessions, jobs — lives in PostgreSQL**. API instances are stateless and upload sessions durable (TTL default 168h), with River job queues, retry/cancel, BLAKE3 integrity hashing, and a built-in disk cache (`varc`) for range reads.

**Security model — optional, server-side.** File-content encryption (`encryption.keys`, versioned 256-bit keys) encrypts payloads **on the Teldrive server** before upload to Telegram (`internal/contentcrypto`: NaCl `secretbox` / XSalsa20-Poly1305 over 64 KiB blocks, scrypt-derived keys; AES name cipher in the same package). `uploads.encryption-required: true` can force it for all new uploads. Three caveats follow from "server-side": (1) the server — its config files and host — is inside the trust boundary, so this is client-side encryption only if we operate the server as part of the client; (2) **the disk cache stores decrypted plaintext ranges even for encrypted uploads** (vendor warning, verbatim in their caching docs); (3) separate `security.data-key` encrypts stored Telegram session/bot tokens in Postgres — losing it bricks credentials, and docs require backing it up separately from DB dumps. Encryption is **off unless keys are configured**; with it off, Telegram holds plaintext and Postgres holds plaintext names/hashes.

**Automation — the strongest of the Telegram set.** Headless server; OpenAPI-backed HTTP API; the rclone fork gives `copy/mount/check` semantics with `chunk_size` 64 Mi–2000 Mi (default 512 Mi), `upload_concurrency`, API keys, trash commands; resumable browser/API sessions; background import jobs with retry. Concurrency knobs multiply (rclone `--transfers` × backend × `telegram.upload-threads` 1–32), and per-account client-side rate limiting plus **bot rotation** (multiple BotFather bots to spread load, with cooldowns) are built in. That last feature cuts both ways: it is also the shape most likely to trip flood heuristics (§3).

**Recovery without the tool — the disqualifier today.** Telegram holds opaque parts; the *only* map from files → parts → channels/messages is the PostgreSQL catalogue. Without a restored DB (plus `data-key`, plus encryption keys), the parts in Telegram are not independently reassemblable by any documented export. Compare rclone-crypt, where each object is self-contained and any stock rclone with the config password decrypts it. For a COLD tier whose entire purpose is surviving tool/host loss, a catalogue-bricking dependency is the wrong failure shape — it recreates, in Postgres, exactly the single point of failure the tier exists to escape.

**Licence & supply-chain flags.** `tgdrive/teldrive` has **no LICENSE file and no detected licence** via the GitHub API (all-rights-reserved default) — internal use is one thing, redistribution/pinning into a shipped product is unpriced legal risk. The rclone fork is MIT but is a *diverging fork binary*: adopting it means tracking `tgdrive/rclone` security fixes yourself, forever, in place of stock rclone. The sample config ships **`app-id: 2496` / a published `app-hash`** (Telegram Web's own application credentials) — directly against API ToS §2.1 ("obtain your own api_id") unless overridden; docs do describe overriding, but the default invites shared-credential use that Telegram can revoke wholesale.

**Resource usage.** Server + PostgreSQL + caches; production-shaped (connection pools, SSE, job workers), i.e. an always-on service to operate, back up, and upgrade — versus a single-file binary. Its `filesystem` backend (`telegram.backend: filesystem`, local-root payloads) is genuinely useful for offline drills (§8).

## 6. Candidate C — `rclone-telegram` (alternative found during search)

`ismailbenhallam/rclone-telegram` — the **origin** repository (Go, MIT, created 2026-11-15, 10 stars / 2 forks, pushed 2026-12-20; `bobsne-tele/rclone-telegram` is a 0-star fork of it, pushed 2026-12-12): official rclone-as-library plus one `telegram` backend speaking MTProto as the user via gotd/td, one private channel per bucket, automatic splitting above 2 GB (4 GB Premium). Every rclone command works on top — including, critically, **`rclone crypt` layering**: AdvisorAI's existing `RcloneCryptBackend` could point at a `telegram:` remote under a crypt remote *unchanged*, keeping encryption and independent recovery in stock rclone. That is architecturally the right shape. The adoption problem is maturity: **10 stars** on a repository created 2026-11-15, and the README's own warning — "experimental… **not** a storage, backup or archival solution" — is disqualifying until an adoption/maintenance record exists. WATCH only.

## 7. Scored comparison

### 7.1 Scores (0–5 per criterion; weighted to /100)

Weights reflect what a COLD tier is *for*: confidentiality and surviving tool loss dominate; provider risk is weighted as heavily as reliability because §3 makes it a first-order loss mode.

| Criterion (weight) | Current: stock rclone-crypt (2 providers) | Telegram Drive | Teldrive + fork | rclone-telegram |
|---|---|---|---|---|
| Security model (20) | **5** — client-side crypt, obscured names, local keys, asserted by qualification | 3 — sound TDENC2 design, but opt-in and explicitly unaudited beta | 3 — optional server-side encryption; plaintext disk-cache caveat; off by default | 3 — none itself; inherits crypt's 5 *if* layered (unproven pairing) |
| Recovery without the tool (15) | **5** — any stock rclone + config password | 2 — complete spec/vectors, but a bespoke reader we'd own | 1 — Postgres catalogue + data-key + part map are load-bearing | 3 — crypt layer decrypts anywhere *if* parts can be enumerated via some MTProto client |
| Automation / headless (15) | 2.5 — excellent CLI, but AdvisorAI adapter is whole-bytes `copyto` with no queue/resume yet (inventory S9) | 2 — durable in-app queues; REST/WebDAV need the GUI app running | **4** — headless server, API, resumable sessions, rclone-shaped fork | **4** — full rclone command set, headless |
| Reliability / maintainability (15) | 4 — upstream rclone is heavily maintained; *provider* gate currently closed (S13, §2) | 3 — weekly releases, 6.4k★, but <1 year old, single-author gravity, 0 open issues | 4 — since 2023, weekly releases, 3.3k★; fork-tracking burden | 1 — origin repo 10★ (created 2026-11-15), self-declared experimental |
| Provider / ToS risk (15) | 4 — conventional providers under contract; risk is provider-specific (Provider B listing) | 2 — Saved Messages as bulk storage; flood/ban exposure | 2 — as Telegram Drive, plus shared-default `api_id` and bot-rotation optics | 2 — same Telegram exposure |
| Resource / ops cost (10) | **5** — one binary, on-demand | 3 — desktop app must stay resident | 2 — server + PostgreSQL + caches to operate/backup | 4 — one binary |
| Licence / stack fit (10) | **5** — MIT, already integrated behind the port | 2 — GPL-3.0; Rust/Tauri alien to Python codebase | 2 — no licence detected on server repo (fork MIT); Go server + fork binary | 5 — MIT; drop-in behind the existing port |
| **Weighted total (/100)** | **86.5** | **49** | **53** | **60** |

Arithmetic check (rclone-telegram): 12+9+12+3+6+8+10 = 60 — it outscores both named candidates on fit, which is precisely why scores must not override the hard gates: its reliability score is a gate failure, not a trade-off (§7.2).

### 7.2 Hard gates for "adopt as optional COLD" — all must pass

| Gate | rclone-crypt | Telegram Drive | Teldrive | rclone-telegram |
|---|---|---|---|---|
| G1. Independent decrypt/reassembly proven without the vendor tool | ✅ stock rclone | ❌ spec-only; reader unwritten, format unaudited | ❌ catalogue-dependent | ❌ pairing unproven |
| G2. Not a single failure domain (≥2 independent providers per `ArchiveAutomation`) | ✅ by construction | ❌ one account/platform | ❌ one account/platform | ❌ one account/platform |
| G3. Licence clear for our use/distribution | ✅ MIT | ⚠️ GPL-3.0 (internal-use analysis needed) | ❌ no licence detected (server) | ✅ MIT |
| G4. Headless, unattended operation | ✅ | ❌ GUI-resident | ✅ | ✅ |
| G5. Provider risk explicitly accepted (dedicated expendable account, own `api_id`) | n/a (contracted) | ❌ owner decision not taken | ❌ owner decision not taken | ❌ owner decision not taken |

No Telegram candidate passes G1+G2 today. G2 is structural: two Telegram accounts are still one platform, one ToS, one flood regime — `ArchiveAutomation`'s "≥2 distinct providers" must never be satisfied by two Telegram remotes.

## 8. Qualification test plan (only if the owner wants a Telegram copy despite §7)

Offline first; no real data and no personal account at any stage. Mirrors the rclone qualification discipline (fresh nonce payloads, immutable hashed evidence, quarantine-on-failure, fixture ≠ qualified).

**Stage 0 — Owner decision (blocking, explicit).** Written acceptance, recorded in the evidence dir: a *dedicated expendable* Telegram account (never the owner's personal account), our own `api_id`/`api_hash` from my.telegram.org (never Teldrive's shipped defaults, never shared credentials), acceptance that the account/files may be restricted or banned without recourse (§3), and that this copy is *additional* — the two conventional rclone-crypt providers remain the qualifying path and S13 stays open until it passes.

**Stage 1 — Offline, no Telegram account (fixture drills).**
- *Teldrive path:* run against `telegram.backend: filesystem` with local Postgres; drive it with the `tgdrive/rclone` fork through a `crypt` remote (the only acceptable encryption layering — AdvisorAI-side, stock-format); verify upload/restore/hash, interrupted-session resume, and behaviour at the 2 GB part boundary.
- *Telegram Drive path (if ever revisited):* write the independent TDENC2 reader from `Docs/TDENC2_FORMAT.md` in Python; pass the published crypto vectors byte-for-byte, including truncation/reorder/bit-flip rejection and the recovery-bundle restore drill — all offline, network disabled.
- Failure-injection: kill mid-upload, corrupt a part, wrong key/passphrase, catalogue loss (for Teldrive: prove what is and isn't recoverable from Telegram parts + a DB dump — expect: not recoverable, which is itself the recorded result).

**Stage 2 — Synthetic-account live drills (owner's expendable account only).** Small synthetic bundles only (≤ a few hundred MB total): put/get/verify through the existing `ArchiveBackend` interface; 2 GB-boundary object; flood-wait observation over a multi-day soak at bundle cadence (sealed partitions, not spool rate); restore after *removing the tool* (independent decrypt per Stage 1 reader / stock rclone); account-restriction behaviour (what does the adapter observe and record?).

**Stage 3 — Go / no-go.** Adopt-as-optional-third-copy only if: independent recovery drill passes on a clean host with the tool uninstalled; zero unexplained flood/ban events during soak; evidence hashed and committed like the rclone qualification roots; and the config posture is recorded honestly (`manual_tested_telegram_*` at best — never "qualified" on fixture evidence). Any failure quarantines the root exactly as Provider B was quarantined; no retry-until-green, no waiver.

**Explicit non-goals for any Telegram path:** never the sole copy; never counted toward the two-provider gate; never fed live spool traffic; never with the owner's personal account or shared `api_id`s; never ahead of S13.

## 9. Risks and open questions

- **Flood economics are unmeasured.** Nobody above has published sustained-throughput data under `FLOOD_WAIT` for multi-GB/day sealed bundles; Stage 2 exists to measure, not assume.
- **Bus factor.** Telegram Drive is <1 year old with weekly releases driven from one author identity; Teldrive is older but its rclone fork is a permanent tracking obligation (124★ fork of a fast-moving upstream).
- **Teldrive licence absence** needs a legal read before any pinning; "no LICENSE file" may also mean the web UI/API generators carry their own terms elsewhere in-tree — unverified at inspection depth.
- **TDENC2 has no third-party audit** (vendor-stated). If Telegram Drive were ever revisited, commissioning/reading an independent review is a precondition, not a nit.
- Whether Telegram eventually enforces Saved-Messages-as-storage at scale is unknowable from the ToS text; §3 is written to survive that uncertainty by never depending on the copy.

## 10. Sources (accessed 2026-12-29)

- Storage inventory #430: `docs/evidence/storage-lifecycle-inventory-2026-12-29.md` (branch `omp/storage-inventory`); runbook `docs/runbooks/rclone-archive-qualification.md`; code `src/advisorai/ports.py`, `src/advisorai/archive/rclone.py`, `src/advisorai/expansion/archive.py`.
- Telegram: <https://telegram.org/tos> · <https://core.telegram.org/api/terms> · <https://core.telegram.org/api/files> · <https://telegram.org/faq_premium>
- Telegram Drive: <https://github.com/caamer20/Telegram-Drive> (README, `Docs/TDENC2_FORMAT.md`, `Docs/ENCRYPTION_RECOVERY_DRILL.md` at `main`; v4.7.2, 2026-12-23)
- Teldrive: <https://github.com/tgdrive/teldrive> (README, `docs/content/docs/configuration/security-and-encryption.mdx`, `.../guides/rclone.mdx`, `.../configuration/caching-and-transfers.mdx`, `.../configuration/telegram.mdx`, `config.sample.yaml`, `internal/contentcrypto/cipher.go` at `main`; 2.0.21, 2026-12-25) · fork <https://github.com/tgdrive/rclone> (v1.76.1, 2026-12-12)
- Alternative: <https://github.com/ismailbenhallam/rclone-telegram> (README at `main`)
- Upstream rclone backend absence verified: <https://rclone.org/teldrive/> (404) and `rclone/rclone` `backend/teldrive/` (404), 2026-12-29.

*No accounts were created, no software was installed, and no data was uploaded for this evaluation. Repository/release figures are point-in-time API observations and will drift.*
