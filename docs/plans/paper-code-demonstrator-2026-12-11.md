# Flagship paper → code → experiment demonstrator (2026-12-11)

**Runner:** `scripts/run_paper_code_demonstrator.py` (gated by
`ADVISORAI_RUN_PAPER_CODE=1`). **Tests:**
`tests/native_delivery/test_paper_code_demonstrator.py` (14 passed; no
network/model). **Machine record:**
`docs/evidence/paper-code-demonstrator-2026-12-11.json`
(schema `advisorai.paper-code-demonstrator/v1`). **Outcome: REJECTED**
(NR-2026-12-11-11) — a valid scientific outcome; the workflow completed
end-to-end and persisted the rejection. I6 stays OPEN (this is evidence,
not a PASS).

## Real vs synthetic labels

| Step | Label | Detail |
|---|---|---|
| Paper | **REAL** | OpenAlex API fetch (no key) of Moskowitz, Ouellette & Pedersen (2012); DOI `10.1016/j.jfineco.2011.11.003`, OpenAlex `W3124639629`. PDF attempted once → HTTP 403 (ScienceDirect paywall): **abstract-only claim fallback**, recorded on the PaperCard. Citation-only use; no full-text content use asserted. |
| Claim → card | **REAL extraction** | Abstract: persistence in returns for 1–12 months. Operationalized as volatility-scaled 12-1 momentum (MOP positioning rule adapted cross-sectionally). `HypothesisCard` persisted **before** any model/eval run. |
| Model/code | **REAL** | Pinned upstream Hermes (`muse-ember-1.1:free` via loopback LiteLLM proxy, #294 pattern) wrote `/sandbox/candidate.py` in bwrap. **2 upstream calls** (proxy-log counted, hard-kill at >15 armed), US$0.0 estimated, 25.0 s. Artifact SHA-256 `e8d2a158…ed88`. Real key only in proxy process (`CredentialResolver` LITELLM scope); secret-absence scan over records passed. Egress denial **not** attested for the Hermes phase (loopback needs host net ns; file toolset only) — disclosed, as #294. |
| Candidate execution | **REAL, sandbox-only** | Host AST-validates (pure `math` only) but never executes candidate code. Scores produced **only** inside bwrap with **no network** (`--unshare-all`, no `--share-net`, cap-drop ALL, `--clearenv`), 300 s timeout; sandbox failures 0. |
| Data/evaluation | **REAL dev folds** | qlib 105-ticker provider (manifest-verified, 632 files, rebuilt manifest), truncated to ≤2022-12-31 **before reads** so 2023+ (CONSUMED) is untouched. Identical #276 accounting: weekly signals, next-open execution, Top20, 5 bps. |

## Preregistered gate (unchanged from #276, fixed before the run)

Pooled rank IC ≥ 0.02 **AND** majority of 7 folds beat EW-universe
buy-and-hold net. Candidate spec given to Hermes verbatim:  
`score = (close[t−21]/close[t−252] − 1) / trailing-60d-return sample vol`
(ddof=1), `None` on insufficient/non-finite data. One candidate, one
trial, no tuning.

## Result (363 weekly intervals, 2016-01-11 → 2022-12-27)

| Signal | Mean rank IC | ICIR | Net % | Gross % | Cost bps | Wins vs EW | Gate |
|---|---|---|---|---|---|---|---|
| **Hermes candidate (vol-scaled 12-1)** | **+0.0152** | +0.058 | **+391.67** | +416.60 | 494.5 | 5/7 | **FAIL (IC leg)** |
| mom12_1 (same-run baseline) | +0.0179 | — | +417.42 | — | — | 5/7 | FAIL (IC, as #276) |
| EW-universe buy-and-hold | — | — | +281.36 | +281.55 | 5.0 | — | baseline |
| SPY buy-and-hold | — | — | +124.83 | +124.94 | 5.0 | — | reference |

Per-fold candidate net vs EW: 2016 +20.72/+31.05 (no), 2017 +41.73/+36.11
(yes), 2018 +6.41/+2.00 (yes), 2019 +38.70/+37.84 (yes), 2020
+51.67/+46.61 (yes), 2021 +12.92/+26.24 (no), 2022 +13.45/−14.39 (yes).

**Accounting cross-check:** the same-run mom12_1 baseline reproduces the
published #276 pooled numbers exactly (IC +0.0179, net +417.42%, EW
+281.36%), so the candidate was judged under identical accounting.
Volatility scaling **lowered** IC (0.0179 → 0.0152) and net vs plain
12-1 momentum on this viewed, survivorship-biased window. The candidate
passes the fold-majority leg (5/7) but fails the preregistered IC leg.

## Persistence proof (Research Brain)

Registry (`ResearchRegistry`, SQLite) holds one record of each type,
all retrievable after store (`registry.get` proof in the machine
record): paper `b4bae5b1…`, hypothesis `80935de7…`, factor
`1b096b63…` (REJECTED), experiment `0bfa94f3…` (REJECTED, metrics
incl. IC/net vs baselines and bounds), validation `2fe35bc4…`
(`approved=false`, rationale records the failed IC leg). Links:
paper→hypothesis→factor→experiment→validation. No promotion; no
trading authority. Rejection also logged as NR-2026-12-11-11.

Bounds honoured: 2/15 upstream calls, 35.0 s total wall (limit 1200 s),
proxy shut down in `finally`, zero secrets in evidence (scan asserted).

## Hermes artifact (as written; SHA-256 `e8d2a158b45f48b3c2588fc38cb6bde70bb3618f402b61a6866d54e7440ced88`)

```python
import math


def score(series, calendar, idx) -> float | None:
    try:
        if series is None or calendar is None:
            return None
        if idx < 252:
            return None
        if idx >= len(calendar):
            return None

        def _close(i):
            date = calendar[i]
            if date not in series:
                return None
            value = series[date]
            if isinstance(value, bool) or isinstance(value, (str, bytes)):
                return None
            try:
                price = float(value)
            except (TypeError, ValueError, OverflowError):
                return None
            if not math.isfinite(price) or price <= 0:
                return None
            return price

        recent = _close(idx - 21)
        distant = _close(idx - 252)
        if recent is None or distant is None:
            return None
        mom = recent / distant - 1

        closes = [_close(j) for j in range(idx - 60, idx + 1)]
        if any(price is None for price in closes):
            return None

        returns = [
            closes[k] / closes[k - 1] - 1 for k in range(1, len(closes))
        ]
        if len(returns) != 60:
            return None

        mean = sum(returns) / len(returns)
        variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        if variance < 0:
            return None
        vol = math.sqrt(variance)
        if not math.isfinite(vol) or vol <= 0:
            return None

        return mom / vol
    except Exception:
        return None
```

## Limitations

Abstract-only paper claim (PDF paywalled, 403 recorded); futures→equity
adaptation; 105-ticker survivorship-biased universe (HIGH residual
bias, carried from #262/#276); dev folds only (2016–2022), 2023+
CONSUMED and never read by this run; Hermes-phase egress not denied
(loopback proxy, disclosed). Reopen trigger: a new preregistration on
PIT constituents with forward (post-2025) evidence — not tuning on this
viewed window.
