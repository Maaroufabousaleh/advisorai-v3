# Picomatch GHSA-fc5q-39xc-vjpf (CVE-2026-112366): no patched release — upstream-wait memo

Status: **BLOCKED on an upstream release that does not exist; the CI gate
currently passes because the advisory was withdrawn, not because a fix
shipped.** No code, lockfile, or CI change is proposed in this PR.
Checked 2026-12-10 against base `072e7c7` (branch `omp/picomatch`).

## Now works

- The dashboard audit gate is green today with zero changes:
  `npm audit --audit-level=high` → `found 0 vulnerabilities`, exit 0.
- The dashboard builds from the committed lockfile (evidence below).
- This is an upstream disposition change, not a repo fix: GitHub withdrew
  GHSA-fc5q-39xc-vjpf on 2026-11-18 as "not a security issue", so npm audit
  no longer reports it. The installed picomatch is still 4.0.5.

Runnable proof (in `dashboard/`, real registry + real lockfile, no fixtures):

```text
$ npm ci            # added 72 packages, exit 0
$ npm ls picomatch vite tinyglobby
└─┬ vite@6.4.6
  ├─┬ fdir@6.5.0
  │ └── picomatch@4.0.5 deduped
  ├── picomatch@4.0.5
  └─┬ tinyglobby@0.2.17
    └── picomatch@4.0.5 deduped
$ npm audit --audit-level=high
found 0 vulnerabilities        # exit 0
$ npm run build                # tsc -b && vite build, exit 0, built in 1.44s
```

## Acceptance

| # | Criterion | Expected | Observed | Verdict |
|---|---|---|---|---|
| 1 | Patched picomatch release exists | version >= 4.0.8 on npm | latest = 4.0.7 (2026-08-24); no 4.0.8+ | FAIL — no patch release |
| 2 | GHSA lists a patched version | patched versions non-empty | `Patched versions: None`; advisory withdrawn 2026-11-18 | FAIL/BLOCKED |
| 3 | Audit gate intact and passing | `npm audit --audit-level=high` exit 0 in CI config unchanged | exit 0 locally; `.github/workflows/ci.yml` untouched | PASS (via withdrawal) |
| 4 | Dashboard builds from lockfile | `npm run build` exit 0 | exit 0 (vite 6.4.6, 1579 modules) | PASS |
| 5 | No gate bypass | no `--force`, overrides, audit exceptions, disputes | none used or proposed | PASS |

## Registry and advisory evidence (2026-12-10, live registry)

- `npm view picomatch`: latest `4.0.7`, published 2026-08-24T14:36:23Z
  (4.0.6 same day; 4.0.5 on 2026-07-02). No version > 4.0.7 exists on any
  dist-tag. GitHub releases agree: latest release `4.0.7`, 2026-08-24.
- GHSA-fc5q-39xc-vjpf / CVE-2026-112366 (ReDoS via single-branch repeated
  extglobs, e.g. `+(*a)`): published 2026-10-19, affected `<= 4.0.7`,
  **patched versions: None**, **withdrawn 2026-11-18** ("not a security
  issue"; maintainer rationale in micromatch/picomatch#235 comment
  6315749381: don't feed untrusted patterns to a glob engine).
- Upstream fix PRs are **open and unmerged**: micromatch/picomatch#237
  (2026-10-22) and #267 (2026-11-18), both `state: OPEN`, `mergedAt: null`.
  No merged fix, let alone a release.
- This supersedes the November record in `docs/paper-v1-work-log.md`
  ("no patched release; still flagged"): the release situation is
  unchanged, but the advisory is now withdrawn, so the gate passes again.

## Dependency path in this repo

From `dashboard/package-lock.json` (sha256
`e14a26d0d0929e82382a53c2a606a62d3bb46ef4844c26d49acab23e96b4bd4a`;
`package.json` sha256
`de02c19eedb0282281d013b7077fa8476deb9105e41b29d25c6cb915f6b1f4e7`):

- Direct (declared): `vite ^6.0.7` in `dashboard/package.json`, locked to
  `vite 6.4.6`; `@vitejs/plugin-react 4.7.0` (locked) only peers vite.
- `vite 6.4.6` → `picomatch ^4.0.2` (direct) and `tinyglobby ^0.2.13`.
- `tinyglobby 0.2.17` (locked) → `picomatch ^4.0.4`; `fdir 6.5.0` under
  vite also resolves the same deduped `picomatch`.
- Installed/locked picomatch: **4.0.5**
  (`sha512-RvwwcruNjI1ncT5xRakeyS9Lf8lcItv34KD+aif+VH9kduAyfYBipGh12274xtenIPZ119/R9BdTBa8gAwSh0A==`).

Latest pins do not change the conclusion (registry metadata only):

- `vite` latest `8.4.2` → `picomatch ^4.0.7`, `tinyglobby ^0.2.17`
  (`tinyglobby 0.2.17`, latest, 2026-05-30 → `picomatch ^4.0.4`).
  Even a major bump resolves picomatch to at most 4.0.7 — the affected
  ceiling — because no patched release exists to resolve to.
- `vite@6.4.6` (`previous` dist-tag, the locked line) → `picomatch ^4.0.2`.

## Options considered (gate intact in all cases)

1. **Bump picomatch 4.0.5 → 4.0.7** (`npm audit fix`): semver-allowed by
   both ranges, but 4.0.7 is inside the advisory's affected range
   (`<=4.0.7`) and the November run already showed it stays flagged while
   the advisory is active. Churn without a fix claim; not done here. An
   opportunistic lockfile refresh to 4.0.7 may be taken later on its own
   merits, never presented as closing this advisory.
2. **Bump vite to 8.x**: breaking major (plugin-react, config) and still
   capped at picomatch 4.0.7. Rejected as churn that cannot clear a
   reinstated advisory.
3. **Overrides / fork of open PR #237/#267, `--force`, audit exception,
   disputing the finding**: rejected — bypasses or circumvents the gate
   and pins unreleased code; expressly out of scope.
4. **Do nothing, record upstream-wait state** (this memo): correct while
   no patched release exists and the advisory stands withdrawn.

Residual risk, honestly stated: the underlying exponential-backtracking
pattern still exists in 4.0.5–4.0.7 (upstream PR #237 demonstrates ~20s
for `+(*a)` against 28 chars on 4.0.7). In this repo picomatch only
matches build-tool globs from committed config (`vite.config.ts`,
tinyglobby/fdir patterns inside the toolchain) — no untrusted pattern
reaches it, and the shipped dashboard does not use it at runtime. Do not
feed user-supplied patterns to it.

## Still missing

- A patched picomatch release (> 4.0.7). Owner: upstream micromatch.
- Any CI signal of a fix today: the green audit is from the withdrawal,
  not from a patched version in the lockfile (still 4.0.5).
- No roadmap phase owns this dependency gate (the I1–I9 board in
  `docs/plans/native-first-integration-roadmap.md` is unchanged); this
  memo carries the Now works / Acceptance / Still missing / Next
  deliverable presentation instead of inventing a board row.

## Next deliverable (watch criteria and confirming signal)

Re-check when any of these becomes true, then bump the lockfile only:

1. `npm view picomatch` shows a version > 4.0.7 (e.g. 4.0.8+) on `latest`; or
2. GHSA-fc5q-39xc-vjpf is un-withdrawn / reissued with non-empty patched
   versions; or
3. micromatch/picomatch#237 or #267 merges **and** a release containing it
   is published (merge alone is not a registry fix).

Confirming CI signal: a PR that only refreshes `dashboard/package-lock.json`
(ranges `^4.0.2` / `^4.0.4` already admit a 4.0.8) in which
`npm ci && npm audit --audit-level=high && npm run build` all exit 0 with
`npm ls picomatch` showing the patched version — the existing
`dashboard-build` job in `.github/workflows/ci.yml`, unchanged. If instead
the advisory stays withdrawn, expect that job to stay green with no action;
record a fresh dated re-check rather than re-running version bumps blindly.
