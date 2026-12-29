# Paper-to-code via the canonical endpoint — Hermes implements, sandbox evaluates (2026-12-29)

**Runner:** `scripts/run_paper_to_code_endpoint.py` (gated by
`ADVISORAI_RUN_PAPER_TO_CODE=1`). **Tests:**
`tests/native_delivery/test_paper_to_code_endpoint.py` (offline; no
network/model). **Machine record:**
`paper-to-code-endpoint-2026-12-29.json` (schema
`advisorai.paper-to-code-endpoint/v1`). **Outcome: DISCARD** (gates
below; negative-results log NR-2026-12-29-16). The workflow completed
end-to-end: literature method → preregistered hypothesis → Hermes code
through the canonical endpoint → sandbox execution → autoresearch
evaluation vs incumbent → recorded verdict. **No promotion**
(validation `approved=false` by design; factor/experiment REJECTED).

## Method and preregistration (fixed before the Hermes call)

Method, in my own words: **short-term reversal** — over a one-month
horizon, stocks that have just fallen tend to rebound relative to
stocks that have just risen (the one-month reversal pattern documented
publicly by Jegadeesh, 1990, *Journal of Financial Economics*). No
copyrighted paper text is reproduced anywhere in this demo; the
citation is bibliographic only, and the operational formula is this
demo's own preregistered definition.

Preregistered candidate (v2 `score(frame, symbol, idx)`):

$$score = -\frac{close[idx]/close[idx-21] - 1}{realized\_vol\_20[idx]}$$

`None` on insufficient history (`idx < 21`), missing/non-finite/≤0
closes or vol. Expected sign: **positive** (higher score = bigger
recent loser per unit vol predicts higher next-week relative return).
Horizon: weekly signals, next-open execution, 1-week holding (frozen
#276 accounting). The preregistration block (spec SHA-256
`spec_sha256` in the JSON) was written to the evidence file at
08:08:27Z, before the first upstream dispatch at 08:09:40Z.

Prior measurements on this same viewed window are disclosed in the
preregistration: pure rev21 IC +0.0087 (#276, repo preregistration),
and a vol-scaled clipped 1–5d reversal refinement at IC 0.02088
(campaign-2 T0 lineage, discarded). This 21-day vol-scaled definition
is a distinct refinement; the window is viewed and survivorship-biased;
gates are unchanged.

## Code generation: Hermes through the canonical endpoint (REAL)

| Item | Result |
|---|---|
| Path | Canonical local endpoint, **direct streaming** (buffered SSE #326; no shim), primary `nvidia/nemotron-3.5-super-vl:free`, `max_output_tokens=8192`, retries 0 |
| Legs / dispatches | **1 leg, 2 dispatches** counted at dispatch (turn 1 `tool_calls=[write_file]`, turn 2 `finish_reason=stop` plain text accepted) — clean 2-turn on the first leg, of ≤6 budgeted |
| Actual provider/model | Nvidia / `nvidia/nemotron-3.5-super-vl-20261015:free` both calls; Hermes exit 0, `completed=true`, 32.7 s; artifact SHA-256 `0116cd6b…d89d` |
| Prompt passthrough | Delegate user-message SHA == SHA-256 of the prompt stripped (Hermes strips the trailing newline), verified offline |
| Auth / paid fail-closed | Wrong token 401 `unauthorized`; correct 200; visible aliases `[advisor-fast]`, all `paid=false`; `advisor-paid` probe 404 |
| Isolation | Sandbox probes: DNS `gaierror`, external TCP `OSError`, HTTPS `URLError`, inner relay `connected`; bwrap `--share-net` absent |
| Cost | Billed/estimated **0.0** on both delegate entries; `spend_zero_verified=true` |
| Endpoint lifecycle | Started for the leg, stopped after (port 4000 verified free); sequential-leg/kill-between posture held (single leg needed) |
| Secrets | Key resolved host-side via `CredentialResolver` (LITELLM scope, name-only in evidence); minted token only as dummy `OPENAI_API_KEY` in sandbox; secret-absence scan over evidence JSON: **pass** |

## Sandbox execution and spec fidelity (REAL, sandbox-only)

Host AST-validated the artifact (pure `math`, 3-arg `score`, no
banned names/dunders — demonstrator allowlist + autoresearch v2
contract) and never executed it. Execution ran only in bwrap
(`--unshare-all`, no `--share-net`, cap-drop ALL, `--clearenv`) over a
PIT-sliced v2 FeatureFrame payload; sandbox failures **0**.

Spec fidelity vs a host-side reference implementation of the
preregistered formula: **36,448 compared pairs, 0 mismatches,
0 extra scores, max abs diff 0.0**. The Hermes artifact implements
the spec exactly (artifact reproduced in the machine record's
workdir; SHA-256 above).

## Evaluation (dev folds ≤2022, frozen #276 accounting)

363 weekly intervals, 2016-01-11 → 2022-12-27, 105 instruments,
Top20, 5 bps, next-open execution, 2023+ truncated before reads.

| Signal | Mean rank IC | ICIR | Net % | Gross % | Fold wins vs EW | Gate legs |
|---|---|---|---|---|---|---|
| **Candidate (vol-scaled 21d reversal)** | **+0.0065** | +0.031 | **+366.27** | +436.36 | **4/7** | IC ✗ · delta ✗ · folds ✓ |
| mom12_1 (incumbent, same run) | +0.0178 | — | +417.42 | — | 5/7 | — |
| EW buy-and-hold | — | — | +281.36 | — | baseline | — |

Per-fold candidate IC / net vs EW: 2016 +0.0566 (+45.17/+31.05 ✓),
2017 −0.0086 (+32.83/+36.11 ✗), 2018 −0.0386 (−10.30/+2.00 ✗),
2019 +0.0455 (+60.57/+37.84 ✓), 2020 −0.0256 (+51.89/+46.61 ✓),
2021 +0.0040 (+16.89/+26.24 ✗), 2022 +0.0129 (−5.47/−14.39 ✓).

Accounting cross-check: the same-run mom12_1 incumbent reproduces the
published #276 pooled numbers (+0.0179 IC, +417.42% net, EW +281.36%),
so the candidate was judged under identical accounting. Vol-scaling
the 21-day reversal slightly **lowered** IC vs pure rev21 (+0.0087 →
+0.0065) on this viewed window.

## Verdict (preregistered campaign gates, informative-only)

| Gate leg | Threshold | Candidate | Pass |
|---|---|---|---|
| Pooled rank IC ≥ adjusted floor (attempt 0) | ≥ 0.030 | +0.0065 | ✗ |
| Delta vs incumbent mom12_1 pooled IC | ≥ +0.005 | −0.0114 | ✗ |
| Fold wins vs EW net | ≥ 4/7 | 4/7 | ✓ |

**DISCARD.** Attribution (ATT13 §9 discipline): pipeline legs all
clean — no transport, adapter, model, or sandbox failure occurred
(single attribution recorded: `gate`, the two failed legs above).
The method at this definition is rejected on this viewed window;
the workflow itself is proven end-to-end through the canonical
endpoint. **No promotion**: validation `approved=false`,
factor/experiment persisted REJECTED regardless of gate outcome.

## Persistence proof (Research Brain)

SQLite registry holds hypothesis `f681739a…`, factor `15b838b5…`
(REJECTED), experiment `1d0d8f8d…` (REJECTED, metrics incl. IC/net vs
incumbent/EW, gate legs, fidelity match), validation `3220d56a…`
(`approved=false`, rationale records no-promotion-by-design + verdict).
Retrieval proof: all true. Links:
hypothesis→factor→experiment→validation. Bounds honoured: 2/6
dispatches, ≥20 s pacing enforced in the shared delegate, retries 0,
$0 verified, 135.0 s total wall, endpoint stopped, port free, zero
secrets in evidence.

## Limitations

Viewed, survivorship-biased 105-ticker dev window (HIGH residual
bias, carried from #262/#276); 2023+ CONSUMED and never read by this
run; this is an informative-only workflow demo, not a promotion
attempt — a keep here would still have needed the full lifecycle.
Reopen trigger: new preregistration on PIT constituents with forward
(post-2025) evidence — not tuning on this viewed window. Logged as
NR-2026-12-29-16.
