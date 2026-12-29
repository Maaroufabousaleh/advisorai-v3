"""Lightweight autoresearch loop (adapted methodology, decision memo
``docs/plans/autoresearch-evaluation-2026-12-11.md``).

Method only — no upstream code is vendored or imported. The loop reuses
existing AdvisorAI owners:

* frozen #276 harness accounting (``scripts/run_simple_baselines.py``,
  imported lazily by path, exactly as the paper-code demonstrator does);
* the demonstrator's AST candidate validator and bubblewrap Hermes
  launcher (the #294 loopback-proxy pattern), reused via the demonstrator
  module — candidate code never executes in the campaign process: live
  candidates require the bwrap no-net runner (fail-closed typed), and the
  explicit test/fake path runs in a spawn subprocess with rlimits, a
  BaseException timeout, and a hard parent kill;
* the Research Brain registry (``ResearchRegistry``) as the trial log of
  record, plus a campaign JSONL mirror.

Finance guards the upstream loop lacks are enforced here: 2023+ is
truncated *before* reads, the keep threshold tightens with every trial
attempted (crashes and discards count), a minimum-improvement delta vs
the incumbent is required, budgets (trials / model calls / wall) are
hard bounds with explicit stop reasons, and there is **no promotion
authority** anywhere in this module — a "keep" only advances the
incumbent for the next trial and records a non-approved validation
proposal. Nothing here writes orders, canonical stores, or promotions.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import multiprocessing
import os
import queue as queue_module
import resource
import signal
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[3]
_HERMES_ENV = "ADVISORAI_AUTORESEARCH_HERMES"
_NS = "autoresearch-v1"

# Feature-contract versions. v1 = legacy ``score(series, calendar, idx)``
# over closes (unchanged default). v2 = typed ``FeatureFrame`` opt-in via
# ``CampaignSpec.feature_contract_version``; see ``build_feature_frame``.
FEATURE_CONTRACT_VERSION = 2
LEGACY_FEATURE_CONTRACT_VERSION = 1
REALIZED_VOL_WINDOW = 20
REALIZED_VOL_MIN_PERIODS = 20
LIQUIDITY_WINDOW = 20
LIQUIDITY_MIN_PERIODS = 20


class GeneratorExhausted(RuntimeError):
    """The hypothesis generator has no more proposals for this campaign."""


class CandidateTimeout(BaseException):
    """Candidate exceeded its per-trial timeout.

    Inherits ``BaseException`` (not ``Exception``) so candidate code wrapping
    its loop in ``except Exception`` cannot swallow a timeout.
    """


class SandboxUnavailable(RuntimeError):
    """Required sandbox (bwrap no-net) unavailable: fail closed, typed."""


class GeneratorInfrastructureFailure(RuntimeError):
    """Host infrastructure failed BEFORE the generator launched (relay UDS, proxy).

    Typed campaign-stop: infrastructure failures are not trials — no trial
    record is written and no call/trial budget is consumed.
    """

    def __init__(self, message: str, *, kind: str = "infrastructure") -> None:
        super().__init__(message)
        self.kind = kind


class ArtifactMissingError(RuntimeError):
    """Generator finished without producing the contracted artifact.

    Structured taxonomy for generator-side learning: ``missing`` names the
    absent contract element(s) instead of an opaque exit-0.
    """

    def __init__(
        self,
        *,
        missing: tuple[str, ...],
        exit_code: int | None = None,
        completed: Any = None,
    ) -> None:
        self.missing = tuple(missing)
        self.exit_code = exit_code
        self.completed = completed
        super().__init__(
            f"artifact_missing:missing={','.join(self.missing)};"
            f"exit={exit_code};completed={completed}"
        )


class CandidateContractError(ValueError):
    """Candidate violates the static artifact contract (pre-dispatch)."""

    def __init__(self, *, missing: tuple[str, ...]) -> None:
        self.missing = tuple(missing)
        super().__init__(
            f"candidate_contract_violated:missing={','.join(self.missing)}"
        )


# ---------------------------------------------------------------------------
# Preregistration-shaped campaign spec
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CampaignSpec:
    """Frozen campaign contract; a change is a new preregistration."""

    campaign_id: str = "autoresearch-2026-12-11"
    hypothesis_families: tuple[str, ...] = ("momentum", "reversal", "lowvol")
    trial_budget: int = 20
    call_budget: int = 20
    wall_budget_seconds: float = 3600.0
    # Preregistered keep thresholds. ``ic_min`` is the base pooled-IC floor;
    # the *trial-adjusted* threshold tightens linearly with every trial
    # attempted (Bonferroni-style adaptation decided in the memo §4.2.3 —
    # the exact tightening rate is part of this frozen spec).
    ic_min: float = 0.03
    ic_tightening_per_trial: float = 0.001
    min_delta: float = 0.005  # vs incumbent pooled IC
    min_fold_wins: int = 4  # dev folds (years) beating EW buy-and-hold net
    dev_years: tuple[int, ...] = tuple(range(2016, 2023))
    window_end: str = "2022-12-31"  # 2023+ CONSUMED/VIEWED; never read
    seeds: tuple[int, ...] = (12345,)
    top_k: int = 20
    trial_timeout_seconds: float = 60.0
    incumbent_name: str = "mom12_1"
    # v1 (legacy score(series, calendar, idx), default) or v2 (FeatureFrame).
    feature_contract_version: int = LEGACY_FEATURE_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.trial_budget < 1:
            raise ValueError("trial_budget must be >= 1")
        if self.call_budget < 1:
            raise ValueError("call_budget must be >= 1")
        if self.wall_budget_seconds <= 0:
            raise ValueError("wall_budget_seconds must be > 0")
        if not self.hypothesis_families:
            raise ValueError("hypothesis_families must be non-empty")
        if not self.dev_years or max(self.dev_years) > 2022:
            raise ValueError("dev_years must be within the 2016-2022 dev window")
        if self.window_end > "2022-12-31":
            raise ValueError("window_end must not extend into consumed 2023+ data")
        if not self.seeds:
            raise ValueError("seeds must be non-empty")
        if self.trial_timeout_seconds <= 0:
            raise ValueError("trial_timeout_seconds must be > 0")
        if self.top_k < 1:
            raise ValueError("top_k must be >= 1")
        if self.ic_min < 0 or self.min_delta < 0 or self.ic_tightening_per_trial < 0:
            raise ValueError("ic thresholds must be >= 0")
        if self.min_fold_wins < 0:
            raise ValueError("min_fold_wins must be >= 0")
        if not self.campaign_id.strip():
            raise ValueError("campaign_id must be non-empty")
        if self.feature_contract_version not in (
            LEGACY_FEATURE_CONTRACT_VERSION,
            FEATURE_CONTRACT_VERSION,
        ):
            raise ValueError("feature_contract_version must be 1 or 2")

    def adjusted_ic_min(self, trials_attempted: int) -> float:
        """Trial-adjusted IC floor after ``trials_attempted`` prior trials."""
        return self.ic_min + self.ic_tightening_per_trial * trials_attempted


# ---------------------------------------------------------------------------
# Bars: the frozen dev snapshot candidates are scored against
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BarsData:
    """In-memory bars. ``truncate`` is applied before any read/scoring."""

    calendar: tuple[str, ...]
    opens: dict[str, dict[str, float]]
    closes: dict[str, dict[str, float]]
    # Optional v2 fields; empty by default so legacy v1 construction and
    # the closes-only scoring path are untouched.
    highs: dict[str, dict[str, float]] = field(default_factory=dict)
    lows: dict[str, dict[str, float]] = field(default_factory=dict)
    volumes: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def max_date(self) -> str | None:
        return self.calendar[-1] if self.calendar else None

    def truncated(self, window_end: str) -> BarsData:
        """Return a copy with every date > ``window_end`` removed.

        This is the 2023+ guard: scoring, interval construction, and
        candidate execution only ever see the returned dev-only bars.
        """
        calendar = tuple(d for d in self.calendar if d <= window_end)
        keep = set(calendar)

        def cut(series_by_sym: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
            return {
                s: {d: v for d, v in series.items() if d in keep}
                for s, series in series_by_sym.items()
            }

        out = BarsData(
            calendar=calendar,
            opens=cut(self.opens),
            closes=cut(self.closes),
            highs=cut(self.highs),
            lows=cut(self.lows),
            volumes=cut(self.volumes),
        )
        if out.max_date is not None and out.max_date > window_end:  # pragma: no cover
            raise AssertionError("dev truncation failed")
        return out

    @classmethod
    def from_provider(cls, provider_root: Path, *, window_end: str) -> BarsData:
        """Load provider bars truncated to dev *before* series reads.

        Open/close are required (legacy path). High/low/volume are read
        from their ``*.day.bin`` files when present; a missing optional
        field file yields an empty mapping (its features are ``None``),
        never a silent substitution. Calendar truncation is a prefix cut,
        so provider start-index offsets stay aligned.
        """
        sb = _load_baselines()
        exp = sb.exp
        provider = Path(provider_root) / "qlib_provider"
        full_calendar = exp.read_calendar(provider)
        calendar = tuple(d for d in full_calendar if d <= window_end)
        instruments = exp.read_instruments(provider)

        def load(field_name: str, *, required: bool) -> dict[str, dict[str, float]]:
            out: dict[str, dict[str, float]] = {}
            for s in instruments:
                if not required and not (
                    provider / "features" / s.lower() / f"{field_name}.day.bin"
                ).exists():
                    continue
                out[s] = exp.read_provider_series(
                    provider, s, field_name, list(calendar)
                )
            return out

        return cls(
            calendar=calendar,
            opens=load("open", required=True),
            closes=load("close", required=True),
            highs=load("high", required=False),
            lows=load("low", required=False),
            volumes=load("volume", required=False),
        )

# ---------------------------------------------------------------------------
# v2 feature contract: causal (PIT) FeatureFrame
#
# Pure functions over calendar-aligned tuples (``float | None`` per date,
# ``None`` = missing/non-finite). Every derived series at row ``t`` uses
# only rows ``<= t`` (trailing windows, same-date cross-section): appending
# future bars therefore cannot change any past feature value, and features
# built from data cut at ``t`` are identical to the prefix of features
# built from full data. Both properties are unit-tested below.
# ``dollar_volume = close * volume`` is a documented approximation (close
# is not vwap / typical price). Ranks are average-rank percentiles in
# ``[0, 1]`` (ties share the average rank; a lone value ranks 0.5).
# ---------------------------------------------------------------------------
_FEATURE_FIELDS: tuple[str, ...] = (
    "open", "high", "low", "close", "volume", "dollar_volume",
    "log_return", "realized_vol_20", "liquidity_20",
)


def _finite_or_none(value: float | None) -> float | None:
    return float(value) if value is not None and math.isfinite(float(value)) else None


def compute_log_returns(
    closes: tuple[float | None, ...],
) -> tuple[float | None, ...]:
    """``log(c[t]/c[t-1])``; ``None`` unless both closes are finite and > 0."""
    out: list[float | None] = []
    prev: float | None = None
    for cur in closes:
        if cur is not None and prev is not None and cur > 0 and prev > 0:
            out.append(math.log(cur / prev))
        else:
            out.append(None)
        prev = cur
    return tuple(out)


def compute_dollar_volume(
    closes: tuple[float | None, ...], volumes: tuple[float | None, ...]
) -> tuple[float | None, ...]:
    """``close * volume`` (documented approximation); ``None`` if either missing."""
    return tuple(
        c * v if c is not None and v is not None else None
        for c, v in zip(closes, volumes, strict=True)
    )


def rolling_mean_causal(
    values: tuple[float | None, ...], *, window: int, min_periods: int
) -> tuple[float | None, ...]:
    """Trailing mean over ``values[t-window+1..t]`` (non-``None`` entries)."""
    out: list[float | None] = []
    for t in range(len(values)):
        seg = [v for v in values[max(0, t - window + 1) : t + 1] if v is not None]
        out.append(math.fsum(seg) / len(seg) if len(seg) >= min_periods else None)
    return tuple(out)


def rolling_std_causal(
    values: tuple[float | None, ...], *, window: int, min_periods: int
) -> tuple[float | None, ...]:
    """Trailing sample std (ddof=1) over ``values[t-window+1..t]``."""
    out: list[float | None] = []
    for t in range(len(values)):
        seg = [v for v in values[max(0, t - window + 1) : t + 1] if v is not None]
        if len(seg) < max(min_periods, 2):
            out.append(None)
            continue
        mean = math.fsum(seg) / len(seg)
        var = math.fsum((v - mean) ** 2 for v in seg) / (len(seg) - 1)
        out.append(math.sqrt(var))
    return tuple(out)


def cross_sectional_pct_ranks(
    by_sym: dict[str, tuple[float | None, ...]],
) -> dict[str, tuple[float | None, ...]]:
    """Per-date average-rank percentile of each symbol's value in ``[0, 1]``."""
    symbols = sorted(by_sym)
    if not symbols:
        return {}
    n_rows = len(next(iter(by_sym.values())))
    ranks: dict[str, list[float | None]] = {s: [None] * n_rows for s in symbols}
    for t in range(n_rows):
        present = [
            (by_sym[s][t], s) for s in symbols if by_sym[s][t] is not None
        ]
        if not present:
            continue
        if len(present) == 1:
            ranks[present[0][1]][t] = 0.5
            continue
        present.sort(key=lambda item: (item[0], item[1]))
        i = 0
        while i < len(present):
            j = i
            while j + 1 < len(present) and present[j + 1][0] == present[i][0]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1.0  # 1-based average rank over ties
            pct = (avg_rank - 1.0) / (len(present) - 1)
            for k in range(i, j + 1):
                ranks[present[k][1]][t] = pct
            i = j + 1
    return {s: tuple(row) for s, row in ranks.items()}


@dataclass(frozen=True)
class FeatureFrame:
    """Versioned v2 feature frame: immutable per-symbol tuples, PIT-cutoff-safe.

    ``calendar``/``asof`` are identical tuples: the availability timestamp
    of row ``t`` is ``calendar[t]``. ``assert_pit`` raises if any row lies
    after the decision index. Candidates never receive this host object;
    the sandbox passes ``to_candidate_payload()`` (plain dict of tuples).
    """

    version: int
    calendar: tuple[str, ...]
    asof: tuple[str, ...]
    symbols: tuple[str, ...]
    decision_idx: int | None
    opens: dict[str, tuple[float | None, ...]]
    highs: dict[str, tuple[float | None, ...]]
    lows: dict[str, tuple[float | None, ...]]
    closes: dict[str, tuple[float | None, ...]]
    volumes: dict[str, tuple[float | None, ...]]
    dollar_volume: dict[str, tuple[float | None, ...]]
    log_return: dict[str, tuple[float | None, ...]]
    realized_vol_20: dict[str, tuple[float | None, ...]]
    liquidity_20: dict[str, tuple[float | None, ...]]
    ranks: dict[str, dict[str, tuple[float | None, ...]]]

    def assert_pit(self, decision_idx: int | None = None) -> None:
        """Raise ``AssertionError`` if any row is after ``decision_idx``."""
        idx = self.decision_idx if decision_idx is None else decision_idx
        if idx is None:
            return
        if not 0 <= idx < len(self.calendar):
            raise AssertionError(f"decision_idx out of range: {idx}")
        if len(self.asof) != len(self.calendar) or any(
            d > self.calendar[idx] for d in self.asof
        ):
            raise AssertionError(f"PIT violation: frame rows after idx {idx}")

    def by_field(self, name: str) -> dict[str, tuple[float | None, ...]]:
        mapping = {
            "open": self.opens, "high": self.highs, "low": self.lows,
            "close": self.closes, "volume": self.volumes,
            "dollar_volume": self.dollar_volume, "log_return": self.log_return,
            "realized_vol_20": self.realized_vol_20,
            "liquidity_20": self.liquidity_20,
        }
        return mapping[name]

    def to_candidate_payload(self) -> dict[str, Any]:
        """Plain-dict-of-tuples mirror for sandboxed candidates (no pandas)."""
        payload: dict[str, Any] = {
            "version": self.version,
            "calendar": self.calendar,
            "asof": self.asof,
            "symbols": self.symbols,
            "decision_idx": self.decision_idx,
        }
        for name in _FEATURE_FIELDS:
            payload[name] = dict(self.by_field(name))
        payload["ranks"] = {f: dict(rows) for f, rows in self.ranks.items()}
        return payload


def _align(
    series_by_sym: dict[str, dict[str, float]], calendar: tuple[str, ...], sym: str
) -> tuple[float | None, ...]:
    row = series_by_sym.get(sym, {})
    return tuple(_finite_or_none(row.get(d)) for d in calendar)


def build_feature_frame(
    bars: BarsData,
    *,
    cutoff_idx: int | None = None,
    window_end: str | None = None,
) -> FeatureFrame:
    """Build a causal v2 frame from ``bars`` (pure; no I/O, no lookahead).

    ``window_end`` truncates the calendar first (2023+ guard); ``cutoff_idx``
    then cuts to rows ``<= cutoff_idx`` of that calendar. With neither, the
    frame spans all of ``bars``. Features at any row depend only on rows
    ``<=`` that row, so cut-at-``t`` frames are prefixes of full frames.
    """
    dev = bars.truncated(window_end) if window_end is not None else bars
    if cutoff_idx is not None and not 0 <= cutoff_idx < len(dev.calendar):
        raise ValueError(f"cutoff_idx out of range: {cutoff_idx}")
    calendar = dev.calendar if cutoff_idx is None else dev.calendar[: cutoff_idx + 1]
    symbols = tuple(sorted(
        set(dev.opens) | set(dev.closes) | set(dev.highs) | set(dev.lows) | set(dev.volumes)
    ))
    fields = {
        "open": {s: _align(dev.opens, calendar, s) for s in symbols},
        "high": {s: _align(dev.highs, calendar, s) for s in symbols},
        "low": {s: _align(dev.lows, calendar, s) for s in symbols},
        "close": {s: _align(dev.closes, calendar, s) for s in symbols},
        "volume": {s: _align(dev.volumes, calendar, s) for s in symbols},
    }
    dollar_volume = {
        s: compute_dollar_volume(fields["close"][s], fields["volume"][s]) for s in symbols
    }
    log_return = {s: compute_log_returns(fields["close"][s]) for s in symbols}
    realized_vol_20 = {
        s: rolling_std_causal(
            log_return[s], window=REALIZED_VOL_WINDOW, min_periods=REALIZED_VOL_MIN_PERIODS
        )
        for s in symbols
    }
    liquidity_20 = {
        s: rolling_mean_causal(
            dollar_volume[s], window=LIQUIDITY_WINDOW, min_periods=LIQUIDITY_MIN_PERIODS
        )
        for s in symbols
    }
    series_by_name: dict[str, dict[str, tuple[float | None, ...]]] = {
        **fields,
        "dollar_volume": dollar_volume,
        "log_return": log_return,
        "realized_vol_20": realized_vol_20,
        "liquidity_20": liquidity_20,
    }
    ranks = {name: cross_sectional_pct_ranks(rows) for name, rows in series_by_name.items()}
    frame = FeatureFrame(
        version=FEATURE_CONTRACT_VERSION,
        calendar=calendar,
        asof=calendar,
        symbols=symbols,
        decision_idx=cutoff_idx,
        opens=fields["open"], highs=fields["high"], lows=fields["low"],
        closes=fields["close"], volumes=fields["volume"],
        dollar_volume=dollar_volume, log_return=log_return,
        realized_vol_20=realized_vol_20, liquidity_20=liquidity_20, ranks=ranks,
    )
    frame.assert_pit()
    return frame


# ---------------------------------------------------------------------------
# Frozen #276 harness (imported, never copied)
# ---------------------------------------------------------------------------
def _load_baselines():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "simple_baselines", ROOT / "scripts" / "run_simple_baselines.py"
    )
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError("simple_baselines_harness_unavailable")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_demonstrator():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "paper_code_demonstrator", ROOT / "scripts" / "run_paper_code_demonstrator.py"
    )
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError("paper_code_demonstrator_unavailable")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def evaluate_scores(
    scores_by_sym: dict[str, dict[str, float | None]],
    bars: BarsData,
    spec: CampaignSpec,
) -> dict[str, Any]:
    """Score a signal matrix under #276 accounting on dev folds only.

    ``bars`` is truncated to ``spec.window_end`` before any date is read;
    pooled IC/net, EW and SPY buy-and-hold baselines, and per-fold wins
    vs EW are computed with the imported #276 segment accounting.
    """
    import numpy as np

    sb = _load_baselines()
    exp = sb.exp
    dev = bars.truncated(spec.window_end)
    calendar = list(dev.calendar)
    if not calendar:
        raise ValueError("no dev bars in window: fail closed")
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = sorted(dev.opens)
    signals = sb.signal_dates_iso(calendar, list(spec.dev_years))
    exec_of = {}
    for sig in signals:
        nxt = cal_idx[sig] + 1
        exec_of[sig] = calendar[nxt] if nxt < len(calendar) else None
    live = [s for s in signals if exec_of[s] is not None]
    intervals = []
    for sig, nxt_sig in zip(live, live[1:], strict=False):
        en = exec_of[nxt_sig]
        if en <= spec.window_end:
            intervals.append((sig, exec_of[sig], en))
    if not intervals:
        raise ValueError("no intervals in dev window: fail closed")

    def realised(iv) -> dict[str, float]:
        _sig, ex, en = iv
        out = {}
        for s in instruments:
            o1, o2 = dev.opens[s].get(ex), dev.opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    realised_by_sig = {iv[0]: realised(iv) for iv in intervals}
    fold_of_sig = {iv[0]: int(iv[0][:4]) for iv in intervals}

    weights: dict[str, dict[str, float]] = {}
    ics_by_fold: dict[int, list[float]] = {}
    all_ics: list[float] = []
    eligible: dict[str, int] = {}
    for sig, ex, _en in intervals:
        scores = {}
        for s in instruments:
            if s not in realised_by_sig[sig]:
                continue
            v = scores_by_sym.get(s, {}).get(sig)
            if v is not None and math.isfinite(v):
                scores[s] = float(v)
        ic = exp.spearman_ic(scores, realised_by_sig[sig])
        if ic is not None:
            ics_by_fold.setdefault(fold_of_sig[sig], []).append(ic)
            all_ics.append(ic)
        weights[ex] = exp.topk_weights(scores, k=spec.top_k)
        eligible[sig] = len(scores)

    open_mat = {
        s: sb.ffilled_open_series(dev.opens[s], calendar, cal_idx) for s in instruments
    }
    folds = sorted({fold_of_sig[iv[0]] for iv in intervals})

    def bounds(ivs):
        return cal_idx[ivs[0][1]], cal_idx[ivs[-1][2]]

    def baseline_weights(start_date: str, end_date: str):
        ew_syms = [s for s in instruments if start_date in dev.opens[s] and end_date in dev.opens[s]]
        spy = (
            sb.buy_and_hold_weights(["SPY"], start_date)
            if "SPY" in dev.opens
            and start_date in dev.opens["SPY"]
            and end_date in dev.opens["SPY"]
            else {}
        )
        return sb.buy_and_hold_weights(ew_syms, start_date), spy

    ps, pe = bounds(intervals)
    pooled = sb.run_segment(weights, ps, pe, open_mat, cal_idx)
    ew_w, spy_w = baseline_weights(calendar[ps], calendar[pe])
    pooled_ew = sb.run_segment(ew_w, ps, pe, open_mat, cal_idx)
    pooled_spy = sb.run_segment(spy_w, ps, pe, open_mat, cal_idx)

    fold_rows: dict[str, dict[str, Any]] = {}
    wins = 0
    for year in folds:
        fivs = [iv for iv in intervals if fold_of_sig[iv[0]] == year]
        fs, fe = bounds(fivs)
        fm = sb.run_segment(
            {ex: weights[ex] for _s, ex, _e in fivs}, fs, fe, open_mat, cal_idx
        )
        few_w, fspy_w = baseline_weights(calendar[fs], calendar[fe])
        few = sb.run_segment(few_w, fs, fe, open_mat, cal_idx)
        fspy = sb.run_segment(fspy_w, fs, fe, open_mat, cal_idx)
        beat = bool(fm["comp_net_pct"] > few["comp_net_pct"])
        wins += int(beat)
        fics = ics_by_fold.get(year, [])
        fold_rows[str(year)] = {
            "mean_ic": float(np.mean(fics)) if fics else None,
            "comp_net_pct": float(fm["comp_net_pct"]),
            "ew_universe_net_pct": float(few["comp_net_pct"]),
            "spy_net_pct": float(fspy["comp_net_pct"]),
            "max_drawdown_pct": fm.get("max_drawdown_pct"),
            "beat_ew": beat,
        }
    mean_ic = float(np.mean(all_ics)) if all_ics else None
    return {
        "mean_ic": mean_ic,
        "pooled_net_pct": float(pooled["comp_net_pct"]),
        "pooled_gross_pct": pooled.get("comp_gross_pct"),
        "pooled_max_drawdown_pct": pooled.get("max_drawdown_pct"),
        "ew_net_pct": float(pooled_ew["comp_net_pct"]),
        "spy_net_pct": float(pooled_spy["comp_net_pct"]),
        "one_way_turnover": pooled.get("one_way_turnover"),
        "fold_wins_vs_ew": wins,
        "n_folds": len(folds),
        "folds": fold_rows,
        "n_intervals": len(intervals),
        "n_ic_signals": len(all_ics),
        "mean_eligible": float(np.mean(list(eligible.values()))) if eligible else None,
        "span": [intervals[0][1], intervals[-1][2]],
        "window_end": spec.window_end,
        "max_date_used": max(intervals[-1][2], calendar[-1] if calendar else ""),
        # max date actually read for intervals/realisation:
        "max_interval_end": intervals[-1][2],
    }


def evaluate_incumbent(bars: BarsData, spec: CampaignSpec) -> dict[str, Any]:
    """Evaluate the preregistered incumbent (default ``mom12_1``) frozen-harness."""
    sb = _load_baselines()
    if spec.incumbent_name not in sb.SIGNAL_DEFS:
        raise ValueError(f"unknown incumbent {spec.incumbent_name!r}")
    score_fn = sb.SIGNAL_DEFS[spec.incumbent_name]
    dev = bars.truncated(spec.window_end)
    cal_idx = {d: i for i, d in enumerate(dev.calendar)}
    scores: dict[str, dict[str, float | None]] = {}
    for sym, series in dev.closes.items():
        row = {}
        for sig in sb.signal_dates_iso(list(dev.calendar), list(spec.dev_years)):
            row[sig] = score_fn(series, list(dev.calendar), cal_idx[sig])
        scores[sym] = row
    return evaluate_scores(scores, bars, spec)


# ---------------------------------------------------------------------------
# Candidate generation port + prompt (autoresearch program.md pattern)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CandidateProposal:
    hypothesis_summary: str
    code: str  # defines score(series, calendar, idx) -> float | None
    family: str = "momentum"
    calls_used: int = 1


@dataclass(frozen=True)
class GeneratorContext:
    prompt: str
    trial_index: int
    seed: int
    incumbent: dict[str, Any]
    results: tuple[TrialRecord, ...]


class HypothesisGenerator(Protocol):
    def generate(self, context: GeneratorContext) -> CandidateProposal: ...


class FakeHypothesisGenerator:
    """Scripted generator for offline tests — never calls a model."""
    expected_calls_per_proposal = 1
    requires_bwrap_sandbox = False

    def __init__(self, proposals: list[CandidateProposal]) -> None:
        self._proposals = list(proposals)
        self.calls_made = 0

    def generate(self, context: GeneratorContext) -> CandidateProposal:
        self.calls_made += 1
        if not self._proposals:
            raise GeneratorExhausted("fake_generator_exhausted")
        return self._proposals.pop(0)


def run_hermes_candidate_via_proxy(
    *,
    prompt: str,
    work: Path,
    secrets_path: Path,
    hermes_venv: Path,
    litellm_venv: Path,
    hermes_clone: Path,
    deadline_seconds: float = 600.0,
) -> CandidateProposal:
    """Real Hermes wiring (separate slice behaviour; env-gated, never in tests).

    Reuses the #294 loopback LiteLLM proxy launcher pattern by delegating to
    the paper-code demonstrator's ``run_hermes_candidate``: the real key
    stays in the proxy process (CredentialResolver LITELLM scope), the
    sandbox child gets only a synthetic key, calls are counted and the run
    is hard-killed at its caps. Disabled unless
    ``ADVISORAI_AUTORESEARCH_HERMES=1`` — this slice makes no real calls.
    """
    if os.environ.get(_HERMES_ENV) != "1":
        raise RuntimeError(
            f"hermes_disabled:set {_HERMES_ENV}=1 to enable real Hermes generation"
        )
    demo = _load_demonstrator()
    record = demo.run_hermes_candidate(
        packet={"autoresearch_prompt": prompt},
        secrets_path=secrets_path,
        hermes_venv=hermes_venv,
        litellm_venv=litellm_venv,
        hermes_clone=hermes_clone,
        work=work,
        deadline=time.monotonic() + deadline_seconds,
    )
    if record.get("status") != "completed" or not record.get("candidate_source"):
        usage = record.get("usage") if isinstance(record.get("usage"), dict) else {}
        raise ArtifactMissingError(
            missing=("candidate_source",),
            completed=usage.get("completed", record.get("completed")),
        )
    calls = record.get("upstream_calls_observed") or 1
    return CandidateProposal(
        hypothesis_summary="hermes_autoresearch_candidate",
        code=str(record["candidate_source"]),
        family="hermes",
        calls_used=int(calls),
    )


class HermesHypothesisGenerator:
    """Env-gated Hermes-backed generator behind the same port."""
    expected_calls_per_proposal = 15  # demonstrator hard call cap per run
    requires_bwrap_sandbox = True  # live candidates never run in-process/subprocess


    def __init__(self, *, work: Path, secrets_path: Path, hermes_venv: Path,
                 litellm_venv: Path, hermes_clone: Path) -> None:
        self._kwargs = dict(
            work=work, secrets_path=secrets_path, hermes_venv=hermes_venv,
            litellm_venv=litellm_venv, hermes_clone=hermes_clone,
        )

    def generate(self, context: GeneratorContext) -> CandidateProposal:
        return run_hermes_candidate_via_proxy(prompt=context.prompt, **self._kwargs)


# ---------------------------------------------------------------------------
# Candidate sandbox evaluation
# ---------------------------------------------------------------------------
def _safe_import(name, globals_=None, locals_=None, fromlist=(), level=0):
    if name != "math" or level:
        raise ImportError(f"candidate_import_forbidden:{name}")
    import math as _math

    return _math


_SAFE_BUILTINS = {
    "__import__": _safe_import,
    "Exception": Exception, "IndexError": IndexError, "KeyError": KeyError,
    "RuntimeError": RuntimeError,
    "TypeError": TypeError, "ValueError": ValueError, "ZeroDivisionError": ZeroDivisionError,
    "abs": abs, "bool": bool, "enumerate": enumerate, "float": float,
    "int": int, "len": len, "max": max, "min": min, "range": range,
    "sum": sum, "zip": zip,
}


# ---------------------------------------------------------------------------
# Candidate artifact contract: validated example + forbidden patterns.
# Mirrors the demonstrator AST allowlist exactly (scripts/
# run_paper_code_demonstrator.py: validate_candidate_source). The policy
# is NOT weakened to admit numpy/pandas/dunders — generation is fixed to
# comply. Campaign-1 evidence: 2/9 trials died on idx.__index__() dunder
# rejection and 3/9 on opaque artifact-missing; the prompt now shows a
# validated example and the contract check below names what is missing.
# ---------------------------------------------------------------------------
EXAMPLE_CANDIDATE_CODE = """\
# family: <one family from the task list>
# hypothesis: 12-to-1 month momentum, most recent month skipped (incumbent shape)
import math


def _close(series, calendar, idx):
    if idx < 0 or idx >= len(calendar):
        return None
    v = series.get(calendar[idx])
    return v if v is not None and math.isfinite(v) and v > 0 else None


def score(series, calendar, idx):
    recent = _close(series, calendar, idx - 21)
    old = _close(series, calendar, idx - 252)
    if recent is None or old is None:
        return None
    return recent / old - 1.0
"""

# v2 validated example: ``score(frame, symbol, idx)`` over a PIT-sliced
# FeatureFrame payload (plain dict of tuples; ``frame["asof"][idx]`` is the
# decision date and no row beyond ``idx`` exists in the payload).
EXAMPLE_V2_CANDIDATE_CODE = """\
# family: <one family from the task list>
# hypothesis: 21-day momentum from v2 close series, skipped if unavailable
import math


def score(frame, symbol, idx):
    closes = frame["close"].get(symbol)
    if closes is None or idx < 21 or idx >= len(closes):
        return None
    cur = closes[idx]
    old = closes[idx - 21]
    if cur is None or old is None or cur <= 0 or old <= 0:
        return None
    if not math.isfinite(cur) or not math.isfinite(old):
        return None
    return cur / old - 1.0
"""

# Mirror of the demonstrator's _BANNED_NAMES (kept in sync deliberately;
# validate_candidate_code remains the authoritative check).
_BANNED_CANDIDATE_NAMES = frozenset(
    {
        "open", "eval", "exec", "__import__", "input", "compile", "globals",
        "locals", "vars", "getattr", "setattr", "delattr", "breakpoint", "help",
    }
)

FORBIDDEN_CANDIDATE_PATTERNS: tuple[str, ...] = (
    "dunder attribute access of any kind: x.__index__(), x.__call__(), "
    "x.__float__(), x.__class__ — pass plain ints/floats instead",
    "imports other than `import math` (no numpy, no pandas, no os/sys, "
    "no from-imports)",
    "banned names: open, eval, exec, __import__, input, compile, globals, "
    "locals, vars, getattr, setattr, delattr, breakpoint, help",
    "global/nonlocal statements, yield / yield from, await",
    "I/O, network, randomness, time, subprocess — pure function only",
)

ALLOWED_CANDIDATE_BUILTINS: tuple[str, ...] = (
    "abs", "bool", "enumerate", "float", "int", "len", "max", "min",
    "range", "sum", "zip",
)


def validate_candidate_contract(code: str) -> tuple[str, ...]:
    """Static (AST-only, never executes) artifact-contract check.

    Returns the missing/violated contract elements, e.g. ``score_symbol``,
    ``score_signature:expected_3_args``, ``dunder_attribute:__index__``,
    ``import:numpy``, ``banned_name:open``. Empty tuple means the shape
    matches the contract; ``validate_candidate_code`` (the demonstrator
    allowlist) stays authoritative and the sandbox stays authoritative
    for execution.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ("syntax",)
    missing: list[str] = []
    score_fn: ast.FunctionDef | None = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "score":
            score_fn = node
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name != "math":
                    missing.append(f"import:{alias.name}")
        elif isinstance(node, ast.ImportFrom):
            missing.append("importfrom")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.Await)):
            missing.append(f"node:{type(node).__name__}")
        elif isinstance(node, ast.Name) and node.id in _BANNED_CANDIDATE_NAMES:
            missing.append(f"banned_name:{node.id}")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            missing.append(f"dunder_attribute:{node.attr}")
    if score_fn is None:
        missing.append("score_symbol")
    else:
        n_args = len(score_fn.args.posonlyargs) + len(score_fn.args.args)
        if n_args != 3 or score_fn.args.vararg is not None or score_fn.args.kwarg is not None:
            missing.append("score_signature:expected_3_args")
    return tuple(dict.fromkeys(missing))


def require_valid_candidate(code: str) -> str:
    """Raise ``CandidateContractError`` naming every violated element."""
    missing = validate_candidate_contract(code)
    if missing:
        raise CandidateContractError(missing=missing)
    return code


def candidate_contract_text() -> str:
    """Prompt block: validated example + forbidden/allowed surface."""
    lines = [
        "## Candidate contract (exact — the AST validator rejects anything else)",
        "Implement ONE top-level `def score(series, calendar, idx) -> float | None`:",
        "series maps ISO date strings to closes, calendar is the ordered ISO date",
        "list, idx is the signal-date index. Return a finite float, or None on",
        "insufficient/invalid data (missing, non-finite, or <= 0 closes).",
        "",
        "### Validated minimal example (incumbent mom12_1 shape — copy this structure)",
        "```python",
        EXAMPLE_CANDIDATE_CODE.rstrip("\n"),
        "```",
        "",
        "### Forbidden patterns (rejected by the AST allowlist; policy is not negotiable)",
        *[f"- {p}" for p in FORBIDDEN_CANDIDATE_PATTERNS],
        "",
        "### Allowed",
        "- `import math` only (numpy/pandas/other imports are forbidden, above)",
        "- pure arithmetic and comparisons over series/calendar/idx",
        f"- builtins: {', '.join(ALLOWED_CANDIDATE_BUILTINS)} (plus standard exception types)",
        "- helper functions are fine; module-level code must not run experiments or I/O",
    ]
    return "\n".join(lines)

def candidate_contract_text_v2() -> str:
    """v2 prompt block: FeatureFrame payload fields + validated example.

    Same AST policy as v1 (``import math`` only, no dunders/banned names);
    no import surface is widened for v2.
    """
    lines = [
        "## Candidate contract v2 (exact — the AST validator rejects anything else)",
        "Implement ONE top-level `def score(frame, symbol, idx) -> float | None`:",
        "frame is an immutable plain-dict FeatureFrame payload (version 2),",
        "PIT-sliced so no row beyond idx exists; frame['asof'][idx] is the",
        "decision date. Per-symbol tuples align with frame['calendar']:",
        "open/high/low/close/volume, dollar_volume (close*volume approx),",
        "log_return, realized_vol_20, liquidity_20, and",
        "ranks[feature][symbol] = per-date cross-sectional pct rank in [0, 1].",
        "Return a finite float, or None on insufficient/invalid data.",
        "",
        "### Validated minimal example (copy this structure)",
        "```python",
        EXAMPLE_V2_CANDIDATE_CODE.rstrip("\n"),
        "```",
        "",
        "### Forbidden patterns (rejected by the AST allowlist; policy is not negotiable)",
        *[f"- {p}" for p in FORBIDDEN_CANDIDATE_PATTERNS],
        "",
        "### Allowed",
        "- `import math` only (numpy/pandas/other imports are forbidden, above)",
        "- pure arithmetic and comparisons over frame/symbol/idx",
        f"- builtins: {', '.join(ALLOWED_CANDIDATE_BUILTINS)} (plus standard exception types)",
        "- helper functions are fine; module-level code must not run experiments or I/O",
    ]
    return "\n".join(lines)


def _uds_connectable(uds_path: Path, *, timeout_seconds: float = 0.5) -> bool:
    """Connect-probe one UDS path (local twin of the relay core probe;
    this module stays free of the heavy capabilities package imports)."""
    if not uds_path.is_socket():
        return False
    import socket as _socket

    probe = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    probe.settimeout(timeout_seconds)
    try:
        probe.connect(str(uds_path))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def wait_for_uds_socket(
    proc: Any,
    uds_path: Path,
    *,
    timeout_seconds: float = 15.0,
    poll_interval_seconds: float = 0.1,
) -> bool:
    """Bounded wait for a relay process to publish its UDS socket.

    Ready means CONNECTABLE (a probe connection succeeds), not merely
    that a socket file exists: a stale socket file from a dead relay --
    or one momentarily visible before its owner exits on a bind refusal
    -- must never read as ready. False on process exit or timeout;
    the caller retries with a fresh process.
    """
    deadline = time.monotonic() + timeout_seconds
    while True:
        if proc.poll() is not None:
            return False
        if _uds_connectable(uds_path):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll_interval_seconds)

def validate_candidate_code(code: str) -> str:
    """AST-validate with the demonstrator's allowlist (pure ``math`` only)."""
    return _load_demonstrator().validate_candidate_source(code)


def _candidate_child_main(
    code: str,
    closes: dict[str, dict[str, float]],
    calendar: list[str],
    signals: list[str],
    timeout_seconds: float,
    result_queue: Any,
) -> None:
    """Spawn-child entry: rlimits, BaseException timeout, report via queue.

    Runs in a fresh ``spawn`` process; the parent hard-kills it on timeout
    regardless of what it reports. ``CandidateTimeout`` (a ``BaseException``)
    cannot be swallowed by candidate ``except Exception`` handlers.
    """
    try:
        cpu_limit = max(1, int(timeout_seconds) + 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
        resource.setrlimit(resource.RLIMIT_AS, (1 << 29, 1 << 29))  # 512 MiB
    except (ValueError, OSError):
        pass

    def _handler(signum, frame):  # noqa: ARG001
        raise CandidateTimeout("candidate_timeout")

    try:
        signal.signal(signal.SIGALRM, _handler)
        signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
        namespace: dict[str, Any] = {"__builtins__": dict(_SAFE_BUILTINS)}
        exec(compile(code, "<candidate>", "exec"), namespace)  # noqa: S102 - AST-validated upstream
        score = namespace.get("score")
        if not callable(score):
            raise ValueError("candidate_score_missing")
        cal_idx = {d: i for i, d in enumerate(calendar)}
        out: dict[str, dict[str, float | None]] = {}
        for sym, series in closes.items():
            row: dict[str, float | None] = {}
            for sig in signals:
                try:
                    v = score(series, calendar, cal_idx[sig])
                except CandidateTimeout:
                    raise
                except Exception:
                    row[sig] = None
                    continue
                if v is None or isinstance(v, bool):
                    row[sig] = None
                elif isinstance(v, (int, float)) and math.isfinite(float(v)):
                    row[sig] = float(v)
                else:
                    row[sig] = None
            out[sym] = row
        result_queue.put(("ok", out))
    except CandidateTimeout:
        result_queue.put(("timeout", "candidate_timeout"))
    except BaseException as exc:  # child-side crash (incl. SystemExit) reported, not raised
        result_queue.put(("crash", f"{type(exc).__name__}: {exc}"))

def _candidate_child_main_v2(
    code: str,
    full_payload: dict[str, Any],
    signals: list[str],
    timeout_seconds: float,
    result_queue: Any,
) -> None:
    """v2 spawn-child: per-signal PIT-sliced immutable frame payload.

    Features are computed once (causally) in the parent; here each signal
    gets a payload sliced to ``idx`` so no future row exists for the
    candidate to read, wrapped in ``MappingProxyType`` over tuples.
    """
    from types import MappingProxyType

    try:
        cpu_limit = max(1, int(timeout_seconds) + 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
        resource.setrlimit(resource.RLIMIT_AS, (1 << 29, 1 << 29))
    except (ValueError, OSError):
        pass

    def _handler(signum, frame):  # noqa: ARG001
        raise CandidateTimeout("candidate_timeout")

    try:
        signal.signal(signal.SIGALRM, _handler)
        signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
        namespace: dict[str, Any] = {"__builtins__": dict(_SAFE_BUILTINS)}
        exec(compile(code, "<candidate>", "exec"), namespace)  # noqa: S102 - AST-validated upstream
        score = namespace.get("score")
        if not callable(score):
            raise ValueError("candidate_score_missing")
        cal_idx = {d: i for i, d in enumerate(full_payload["calendar"])}
        out: dict[str, dict[str, float | None]] = {
            s: {} for s in full_payload["symbols"]
        }
        for sig in signals:
            idx = cal_idx[sig]
            payload: dict[str, Any] = {
                "version": full_payload["version"],
                "calendar": full_payload["calendar"][: idx + 1],
                "asof": full_payload["asof"][: idx + 1],
                "symbols": full_payload["symbols"],
                "decision_idx": idx,
            }
            for name in _FEATURE_FIELDS:
                payload[name] = MappingProxyType(
                    {s: row[: idx + 1] for s, row in full_payload[name].items()}
                )
            payload["ranks"] = MappingProxyType(
                {
                    f: MappingProxyType(
                        {s: row[: idx + 1] for s, row in rows.items()}
                    )
                    for f, rows in full_payload["ranks"].items()
                }
            )
            assert payload["asof"][-1] == sig  # PIT: no row after decision idx
            frame = MappingProxyType(payload)
            for sym in full_payload["symbols"]:
                try:
                    v = score(frame, sym, idx)
                except CandidateTimeout:
                    raise
                except Exception:
                    out[sym][sig] = None
                    continue
                if v is None or isinstance(v, bool):
                    out[sym][sig] = None
                elif isinstance(v, (int, float)) and math.isfinite(float(v)):
                    out[sym][sig] = float(v)
                else:
                    out[sym][sig] = None
        result_queue.put(("ok", out))
    except CandidateTimeout:
        result_queue.put(("timeout", "candidate_timeout"))
    except BaseException as exc:
        result_queue.put(("crash", f"{type(exc).__name__}: {exc}"))


# Parent queue wait must outwait spawn bootstrap + the in-child alarm +
# teardown/reporting. The child's SIGALRM timer starts only after the
# spawn interpreter has bootstrapped (imports of this module in a fresh
# interpreter, slow on a loaded/remote FS -- ~8s observed in CI #362),
# so the old ``trial_timeout + 5`` parent deadline could fire before a
# good candidate finished work well within its own alarm, mislabelling
# it ``CandidateTimeout``. The in-child alarm stays authoritative: a
# child that genuinely overruns it reports ``timeout`` itself; the
# parent deadline is only a fail-closed backstop for a child that
# never reports at all.
_SPAWN_PARENT_BOOTSTRAP_MIN_SECONDS = 20.0
_SPAWN_PARENT_BOOTSTRAP_FRACTION = 0.5
_SPAWN_PARENT_TEARDOWN_SECONDS = 5.0


def _spawn_parent_wait_seconds(timeout_seconds: float) -> float:
    """Parent queue deadline: ``trial_timeout + bootstrap + teardown``.

    Bootstrap allowance is ``max(20s, 0.5 * trial_timeout)`` -- generous
    against slow-FS spawn bootstrap while scaling with long trials.
    """
    timeout = max(0.0, float(timeout_seconds))
    bootstrap = max(
        _SPAWN_PARENT_BOOTSTRAP_MIN_SECONDS,
        _SPAWN_PARENT_BOOTSTRAP_FRACTION * timeout,
    )
    return timeout + bootstrap + _SPAWN_PARENT_TEARDOWN_SECONDS


def _spawn_candidate(
    target: Any, prefix_args: tuple[Any, ...], timeout_seconds: float
) -> dict[str, dict[str, float | None]]:
    """Spawn a candidate child (queue appended last), hard-kill on timeout."""
    ctx = multiprocessing.get_context("spawn")
    result_queue = ctx.Queue()
    proc = ctx.Process(
        target=target, args=(*prefix_args, result_queue), daemon=True
    )
    parent_wait_seconds = _spawn_parent_wait_seconds(timeout_seconds)
    started = time.monotonic()
    proc.start()
    status, payload = "timeout", "candidate_timeout"
    try:
        try:
            status, payload = result_queue.get(timeout=parent_wait_seconds)
        except queue_module.Empty:
            waited_seconds = time.monotonic() - started
            status, payload = (
                "timeout",
                "candidate_timeout_killed:"
                f"waited_seconds={waited_seconds:.3f};"
                f"parent_deadline_seconds={parent_wait_seconds:.3f};"
                f"timeout_seconds={float(timeout_seconds):.3f}",
            )
    finally:
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=2.0)
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=5.0)
        result_queue.close()
    if status == "timeout":
        raise CandidateTimeout(str(payload))
    if status != "ok":
        raise RuntimeError(f"candidate_child_crash:{payload}")
    return payload  # type: ignore[return-value]


def _evaluate_via_subprocess(
    code: str,
    closes: dict[str, dict[str, float]],
    calendar: list[str],
    signals: list[str],
    timeout_seconds: float,
) -> dict[str, dict[str, float | None]]:
    return _spawn_candidate(
        _candidate_child_main,
        (code, closes, calendar, signals, timeout_seconds),
        timeout_seconds,
    )


def _evaluate_v2_via_subprocess(
    code: str,
    full_payload: dict[str, Any],
    signals: list[str],
    timeout_seconds: float,
) -> dict[str, dict[str, float | None]]:
    return _spawn_candidate(
        _candidate_child_main_v2,
        (code, full_payload, signals, timeout_seconds),
        timeout_seconds,
    )


def _sandbox_failure_message(record: dict[str, Any]) -> str:
    """Surface the bwrap child's captured tails; never double-wrap."""
    failure = str(record.get("failure"))
    detail = (
        failure if failure.startswith("sandbox_eval_failed") else f"sandbox_eval_failed:{failure}"
    )
    stderr_tail = str(record.get("stderr_tail") or "")[-400:]
    stdout_tail = str(record.get("stdout_tail") or "")[-200:]
    if stderr_tail and "stderr_tail=" not in detail:
        detail += f" stderr_tail={stderr_tail!r}"
    if stdout_tail and "stdout_tail=" not in detail:
        detail += f" stdout_tail={stdout_tail!r}"
    return detail


def evaluate_candidate_code(
    code: str,
    bars: BarsData,
    spec: CampaignSpec,
    *,
    sandbox_mode: str = "subprocess",
    hermes_venv: Path | None = None,
    hermes_clone: Path | None = None,
    work: Path | None = None,
) -> dict[str, dict[str, float | None]]:
    """Execute a candidate over dev-truncated bars; return the signal matrix.

    Modes (fail closed, no silent fallback):
    * ``"bwrap"`` — required for live/Hermes candidates: the demonstrator's
      bubblewrap no-network runner. ``hermes_venv``/``hermes_clone``/``work``
      must all be supplied and bwrap present, else ``SandboxUnavailable``.
    * ``"subprocess"`` — explicit test/fake-generator path: spawn child with
      rlimits (CPU/AS) and a hard parent kill on timeout; the in-child
      timeout is a ``BaseException`` candidate ``except Exception`` cannot
      swallow. In-process execution has been removed entirely.
    """
    if sandbox_mode not in ("bwrap", "subprocess"):
        raise ValueError(
            f"sandbox_mode_unsupported:{sandbox_mode} (in-process eval removed)"
        )
    dev = bars.truncated(spec.window_end)
    calendar = list(dev.calendar)
    sb = _load_baselines()
    signals = sb.signal_dates_iso(calendar, list(spec.dev_years))
    validate_candidate_code(code)

    if spec.feature_contract_version == FEATURE_CONTRACT_VERSION:
        # v2: same AST policy, no widened imports. The demonstrator now
        # has a real v2 bwrap runner (FeatureFrame payload, PIT-sliced
        # inside bwrap); missing bwrap deps still fail closed with typed
        # SandboxUnavailable — never a subprocess or legacy-closes
        # fallback for live candidates.
        frame = build_feature_frame(dev)
        if sandbox_mode == "bwrap":
            if hermes_venv is None or hermes_clone is None or work is None:
                raise SandboxUnavailable(
                    "sandbox_unavailable:v2 bwrap runner requires "
                    "hermes_venv, hermes_clone and work; refusing "
                    "subprocess fallback for v2 candidates"
                )
            demo = _load_demonstrator()
            try:
                record = demo.run_sandbox_evaluation_v2(
                    candidate_source=code,
                    frame_payload=frame.to_candidate_payload(),
                    signals=signals,
                    hermes_venv=hermes_venv,
                    hermes_clone=hermes_clone,
                    work=work,
                )
            except RuntimeError as exc:
                if "sandbox_unavailable" in str(exc) or "bwrap" in str(exc):
                    raise SandboxUnavailable(str(exc)) from exc
                raise
            if record.get("status") != "completed":
                if "timeout" in str(record.get("failure")):
                    raise CandidateTimeout(str(record.get("failure")))
                raise RuntimeError(_sandbox_failure_message(record))
            return {
                sym: {sig: row.get(sig) for sig in signals}
                for sym, row in (record.get("scores") or {}).items()
            }
        return _evaluate_v2_via_subprocess(
            code,
            frame.to_candidate_payload(),
            signals,
            spec.trial_timeout_seconds,
        )

    if sandbox_mode == "bwrap":
        if hermes_venv is None or hermes_clone is None or work is None:
            raise SandboxUnavailable(
                "sandbox_unavailable:bwrap runner requires hermes_venv, "
                "hermes_clone and work; refusing subprocess fallback for live candidates"
            )
        demo = _load_demonstrator()
        try:
            record = demo.run_sandbox_evaluation(
                candidate_source=code,
                calendar=calendar,
                closes={s: dict(series) for s, series in dev.closes.items()},
                signals=signals,
                hermes_venv=hermes_venv,
                hermes_clone=hermes_clone,
                work=work,
            )
        except RuntimeError as exc:
            if "sandbox_unavailable" in str(exc) or "bwrap" in str(exc):
                raise SandboxUnavailable(str(exc)) from exc
            raise
        if record.get("status") != "completed":
            if "timeout" in str(record.get("failure")):
                raise CandidateTimeout(str(record.get("failure")))
            raise RuntimeError(_sandbox_failure_message(record))
        return {
            sym: {sig: row.get(sig) for sig in signals}
            for sym, row in (record.get("scores") or {}).items()
        }

    return _evaluate_via_subprocess(
        code,
        {s: dict(series) for s, series in dev.closes.items()},
        calendar,
        signals,
        spec.trial_timeout_seconds,
    )


# ---------------------------------------------------------------------------
# Keep / discard decision (no promotion authority)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TrialRecord:
    trial_id: str
    campaign_id: str
    trial_index: int
    hypothesis_summary: str
    family: str
    code_sha256: str
    verdict: str  # keep | discard | crash | timeout
    metrics: dict[str, Any] | None
    adjusted_ic_min: float
    incumbent_mean_ic: float | None
    reasons: tuple[str, ...]
    calls_used: int
    wall_seconds: float
    promoted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def decide_verdict(
    metrics: dict[str, Any],
    incumbent_mean_ic: float | None,
    spec: CampaignSpec,
    trials_attempted: int,
) -> tuple[str, tuple[str, ...], float]:
    """Keep iff ALL pass: trial-adjusted IC, min-delta vs incumbent
    (fail-closed when incumbent IC is missing), pooled net > EW pooled
    net (from the frozen harness), and fold wins >= preregistered min."""
    adjusted = spec.adjusted_ic_min(trials_attempted)
    reasons: list[str] = []
    mean_ic = metrics.get("mean_ic")
    if mean_ic is None or float(mean_ic) < adjusted:
        reasons.append(f"ic_below_adjusted_min:{mean_ic}<{adjusted:.4f}")
    if incumbent_mean_ic is None or mean_ic is None:
        reasons.append("incumbent_ic_missing:fail_closed_no_replacement")
    elif float(mean_ic) < incumbent_mean_ic + spec.min_delta:
        reasons.append(
            f"ic_below_incumbent_plus_min_delta:{mean_ic}<"
            f"{incumbent_mean_ic + spec.min_delta:.4f}"
        )
    pooled_net = metrics.get("pooled_net_pct")
    ew_net = metrics.get("ew_net_pct")
    if pooled_net is None or ew_net is None or not float(pooled_net) > float(ew_net):
        reasons.append(f"pooled_net_not_above_ew:{pooled_net}!>{ew_net}")
    if int(metrics.get("fold_wins_vs_ew") or 0) < spec.min_fold_wins:
        reasons.append(
            f"fold_wins_below_min:{metrics.get('fold_wins_vs_ew')}<{spec.min_fold_wins}"
        )
    return ("keep" if not reasons else "discard"), tuple(reasons), adjusted


# ---------------------------------------------------------------------------
# Registry + JSONL logging (every trial, crashes included)
# ---------------------------------------------------------------------------
def _trial_uid(spec: CampaignSpec, trial_index: int, code_sha256: str, kind: str):
    return uuid5(NAMESPACE_URL, f"{_NS}:{spec.campaign_id}:{kind}:{trial_index}:{code_sha256}")


def _store_trial(
    registry: Any,
    spec: CampaignSpec,
    record: TrialRecord,
    code: str,
    metrics: dict[str, Any] | None,
    created_at: datetime,
) -> None:
    from advisorai.research.cards import (
        ArtifactStatus,
        CandidateFactorArtifact,
        ExperimentArtifact,
        ValidationReport,
    )

    status = (
        ArtifactStatus.VALIDATED
        if record.verdict == "keep"
        else ArtifactStatus.REJECTED
    )
    factor = registry.store(
        CandidateFactorArtifact(
            artifact_id=_trial_uid(spec, record.trial_index, record.code_sha256, "factor"),
            created_at=created_at,
            dsl_ast_hash=record.code_sha256,
            dsl_source=code or "# candidate unavailable\n",
            lineage=(
                f"campaign:{spec.campaign_id}",
                f"trial:{record.trial_index}",
                f"family:{record.family}",
            ),
            universe="dev-2016-2022-truncated",
            status=status,
        ),
        record_type="factor",
    )
    str_metrics = {k: json.dumps(v, sort_keys=True, default=str) for k, v in (metrics or {}).items()}
    str_metrics.update(
        {
            "verdict": record.verdict,
            "campaign_id": spec.campaign_id,
            "trading_authority": "none",
            "promoted": "false",
        }
    )
    experiment = registry.store(
        ExperimentArtifact(
            artifact_id=_trial_uid(spec, record.trial_index, record.code_sha256, "experiment"),
            created_at=created_at,
            candidate_id=factor.artifact_id,
            code_hash=record.code_sha256,
            data_snapshot_hash=hashlib.sha256(
                json.dumps((metrics or {}).get("span"), sort_keys=True).encode()
            ).hexdigest(),
            environment_hash=hashlib.sha256(b"autoresearch-v1").hexdigest(),
            windows=tuple(f"dev-{y}" for y in spec.dev_years),
            metrics=str_metrics,
            costs={"calls_used": str(record.calls_used)},
            seeds=spec.seeds,
            trial_count=record.trial_index + 1,
            status=status,
        ),
        record_type="experiment",
    )
    registry.link(factor.artifact_id, experiment.artifact_id, "factor_tested_by_experiment")
    if record.verdict == "keep":
        # A keep is a validation *proposal* only — approved stays False and
        # no PromotionDecision is ever written by this module.
        registry.store(
            ValidationReport(
                artifact_id=_trial_uid(spec, record.trial_index, record.code_sha256, "validation"),
                created_at=created_at,
                experiment_id=experiment.artifact_id,
                leakage_check="AST-validated pure-math candidate; dev-truncated bars only",
                temporal_validation="weekly signals, next-open execution, dev folds 2016-2022",
                multiple_testing=(
                    f"trial-adjusted IC floor {record.adjusted_ic_min:.4f} "
                    f"after {record.trial_index} prior trials"
                ),
                independent_replay="pending separate Nautilus replay; loop never replays",
                stability="fold wins vs EW recorded per trial",
                portfolio_incrementality="min-delta vs incumbent enforced in loop",
                approved=False,
                rationale="loop keep advances incumbent only; promotion forbidden here",
            ),
            record_type="validation",
        )


def build_prompt(
    spec: CampaignSpec,
    incumbent: dict[str, Any],
    results: tuple[TrialRecord, ...],
) -> str:
    """autoresearch program.md pattern: incumbent + markdown results table."""
    lines = [
        f"# Autoresearch campaign {spec.campaign_id}",
        "",
        "## Incumbent (beat this to keep)",
        f"- mean_ic: {incumbent.get('mean_ic')}",
        f"- pooled_net_pct: {incumbent.get('pooled_net_pct')}",
        f"- fold_wins_vs_ew: {incumbent.get('fold_wins_vs_ew')}/{incumbent.get('n_folds')}",
        "",
        "## Results so far",
        "| trial | verdict | mean_ic | fold_wins | hypothesis |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        ic = (r.metrics or {}).get("mean_ic")
        wins = (r.metrics or {}).get("fold_wins_vs_ew")
        lines.append(
            f"| {r.trial_index} | {r.verdict} | {ic} | {wins} | {r.hypothesis_summary} |"
        )
    lines += [
        "",
        "## Task",
        f"Propose ONE factor candidate from families {list(spec.hypothesis_families)}.",
        f"Keep bar: trial-adjusted IC >= {spec.ic_min} (tightens per trial), "
        f">= incumbent + {spec.min_delta}, fold wins >= {spec.min_fold_wins}.",
        candidate_contract_text_v2()
        if spec.feature_contract_version == FEATURE_CONTRACT_VERSION
        else candidate_contract_text(),
        "",
        "A keep is not a promotion. Output candidate code only.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Bounded loop runner
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CampaignResult:
    spec: CampaignSpec
    records: tuple[TrialRecord, ...]
    incumbent: dict[str, Any]
    stop_reason: str
    total_calls: int
    wall_seconds: float
    promoted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.spec.campaign_id,
            "stop_reason": self.stop_reason,
            "total_calls": self.total_calls,
            "wall_seconds": self.wall_seconds,
            "promoted": self.promoted,
            "incumbent_mean_ic": self.incumbent.get("mean_ic"),
            "trials": [r.to_dict() for r in self.records],
        }


def run_campaign(
    spec: CampaignSpec,
    generator: HypothesisGenerator,
    bars: BarsData,
    *,
    incumbent_metrics: dict[str, Any] | None = None,
    registry: Any | None = None,
    log_path: Path | None = None,
    enable_promotion: bool = False,
    created_at: datetime | None = None,
    sandbox_mode: str = "subprocess",
    hermes_venv: Path | None = None,
    hermes_clone: Path | None = None,
    sandbox_work: Path | None = None,
) -> CampaignResult:
    """Run a bounded campaign. No promotion action exists in this function.

    Sandbox posture is fail-closed: a live generator (``requires_bwrap_sandbox``,
    e.g. Hermes) forces ``sandbox_mode="bwrap"`` and any
    ``SandboxUnavailable`` stops the campaign after logging the trial.
    The ``"subprocess"`` mode is the explicit test/fake-generator path.
    Generator and registry failures become logged failed trials; the
    campaign stops only on budget / generator exhaustion / sandbox failure.
    """
    if enable_promotion:
        raise ValueError("promotion_forbidden:autoresearch loop has no promotion authority")
    started = time.monotonic()
    created = created_at or datetime.now(UTC)
    incumbent = (
        dict(incumbent_metrics)
        if incumbent_metrics is not None
        else evaluate_incumbent(bars, spec)
    )
    try:
        promotions_before = registry.count("promotion") if registry is not None else 0
    except Exception:  # broken registry must not lose the campaign; trials note it
        promotions_before = None
    effective_mode = (
        "bwrap" if getattr(generator, "requires_bwrap_sandbox", False) else sandbox_mode
    )
    expected_calls = max(1, int(getattr(generator, "expected_calls_per_proposal", 1) or 1))
    records: list[TrialRecord] = []
    total_calls = 0
    stop_reason = "trial_budget"
    log_fh = log_path.open("a", encoding="utf-8") if log_path is not None else None

    def _emit(record: TrialRecord, code: str, metrics: dict[str, Any] | None) -> None:
        if registry is not None:
            try:
                _store_trial(registry, spec, record, code, metrics, created)
            except Exception as exc:  # logged failed trial, never lost
                record = replace(
                    record,
                    reasons=record.reasons
                    + (f"registry_store_failed:{type(exc).__name__}:{exc}",),
                )
        records.append(record)
        if log_fh is not None:
            log_fh.write(json.dumps(record.to_dict(), sort_keys=True, default=str) + "\n")
            log_fh.flush()

    try:
        while len(records) < spec.trial_budget:
            if time.monotonic() - started > spec.wall_budget_seconds:
                stop_reason = "wall_budget"
                break
            # Call budget is checked BEFORE generation (expected calls).
            if total_calls + expected_calls > spec.call_budget:
                stop_reason = "call_budget"
                break
            trial_index = len(records)
            trial_started = time.monotonic()
            seed = spec.seeds[trial_index % len(spec.seeds)]
            context = GeneratorContext(
                prompt=build_prompt(spec, incumbent, tuple(records)),
                trial_index=trial_index,
                seed=seed,
                incumbent=dict(incumbent),
                results=tuple(records),
            )
            try:
                proposal = generator.generate(context)
            except GeneratorExhausted:
                stop_reason = "generator_exhausted"
                break
            except KeyboardInterrupt:
                raise
            except GeneratorInfrastructureFailure:
                # Host infra failed before the generator launched: typed
                # campaign-stop, NOT a trial — no record, no budget burned.
                stop_reason = "infrastructure_failed"
                break
            except BaseException as exc:  # generator-side failure: logged trial, campaign survives
                total_calls += expected_calls
                fail_code = "# generator failed\n"
                if isinstance(exc, (ArtifactMissingError, CandidateContractError)):
                    reason = str(exc)
                else:
                    reason = f"generator_failed:{type(exc).__name__}:{exc}"
                record = TrialRecord(
                    trial_id=str(
                        _trial_uid(
                            spec,
                            trial_index,
                            hashlib.sha256(fail_code.encode()).hexdigest(),
                            "trial",
                        )
                    ),
                    campaign_id=spec.campaign_id,
                    trial_index=trial_index,
                    hypothesis_summary="generator_failed",
                    family="generator_error",
                    code_sha256=hashlib.sha256(fail_code.encode()).hexdigest(),
                    verdict="crash",
                    metrics=None,
                    adjusted_ic_min=spec.adjusted_ic_min(trial_index),
                    incumbent_mean_ic=incumbent.get("mean_ic"),
                    reasons=(reason,),
                    calls_used=expected_calls,
                    wall_seconds=time.monotonic() - trial_started,
                    promoted=False,
                )
                _emit(record, fail_code, None)
                continue
            if total_calls + proposal.calls_used > spec.call_budget:
                stop_reason = "call_budget"
                break
            total_calls += proposal.calls_used

            code_sha = hashlib.sha256(proposal.code.encode()).hexdigest()
            metrics: dict[str, Any] | None = None
            reasons: tuple[str, ...] = ()
            adjusted = spec.adjusted_ic_min(trial_index)
            incumbent_ic = incumbent.get("mean_ic")
            sandbox_failed = False
            contract_missing = validate_candidate_contract(proposal.code)
            if contract_missing:
                # Pre-dispatch static contract check: structured crash
                # reason naming the violated elements. Execution still
                # belongs solely to the sandbox; this never runs code.
                verdict, reasons = "crash", (
                    "candidate_contract_violated:missing="
                    + ",".join(contract_missing),
                )
            else:
                try:
                    scores = evaluate_candidate_code(
                        proposal.code,
                        bars,
                        spec,
                        sandbox_mode=effective_mode,
                        hermes_venv=hermes_venv,
                        hermes_clone=hermes_clone,
                        work=sandbox_work,
                    )
                    metrics = evaluate_scores(scores, bars, spec)
                    verdict, reasons, adjusted = decide_verdict(
                        metrics,
                        float(incumbent_ic) if incumbent_ic is not None else None,
                        spec,
                        trial_index,
                    )
                    if verdict == "keep":
                        incumbent = dict(metrics)  # incumbent replacement; not promotion
                except CandidateTimeout as exc:
                    verdict, reasons = "timeout", (str(exc),)
                except SandboxUnavailable as exc:
                    verdict, reasons = "crash", (f"SandboxUnavailable:{exc}",)
                    sandbox_failed = True
                except Exception as exc:  # crash is a first-class logged trial
                    verdict, reasons = "crash", (f"{type(exc).__name__}: {exc}",)
            record = TrialRecord(
                trial_id=str(
                    _trial_uid(spec, trial_index, code_sha, "trial")
                ),
                campaign_id=spec.campaign_id,
                trial_index=trial_index,
                hypothesis_summary=proposal.hypothesis_summary,
                family=proposal.family,
                code_sha256=code_sha,
                verdict=verdict,
                metrics=metrics,
                adjusted_ic_min=adjusted,
                incumbent_mean_ic=float(incumbent_ic) if incumbent_ic is not None else None,
                reasons=reasons,
                calls_used=proposal.calls_used,
                wall_seconds=time.monotonic() - trial_started,
                promoted=False,
            )
            assert record.promoted is False
            _emit(record, proposal.code, metrics)
            if sandbox_failed:
                stop_reason = "sandbox_unavailable"
                break
            if time.monotonic() - started > spec.wall_budget_seconds:
                stop_reason = "wall_budget"
                break
    finally:
        if log_fh is not None:
            log_fh.close()

    result = CampaignResult(
        spec=spec,
        records=tuple(records),
        incumbent=dict(incumbent),
        stop_reason=stop_reason,
        total_calls=total_calls,
        wall_seconds=time.monotonic() - started,
        promoted=False,
    )
    assert result.promoted is False
    if registry is not None and promotions_before is not None:
        try:
            assert registry.count("promotion") == promotions_before, (
                "autoresearch loop must never write a PromotionDecision"
            )
        except AssertionError:
            raise
        except Exception:
            pass  # broken registry already annotated on the trials
    return result


# ---------------------------------------------------------------------------
# Optional Prefect wrapper (core loop stays prefect-free; cf. I3 native.py)
# ---------------------------------------------------------------------------
def write_bars_json(bars: BarsData, path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "calendar": list(bars.calendar),
                "opens": bars.opens,
                "closes": bars.closes,
                "highs": bars.highs,
                "lows": bars.lows,
                "volumes": bars.volumes,
            }
        ),
        encoding="utf-8",
    )


def load_bars_json(path: Path, *, window_end: str | None = None) -> BarsData:
    """Load bars JSON, truncated to ``window_end`` when given (truncating loader)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = BarsData(
        calendar=tuple(data["calendar"]),
        opens={s: dict(row) for s, row in data["opens"].items()},
        closes={s: dict(row) for s, row in data["closes"].items()},
        highs={s: dict(row) for s, row in data.get("highs", {}).items()},
        lows={s: dict(row) for s, row in data.get("lows", {}).items()},
        volumes={s: dict(row) for s, row in data.get("volumes", {}).items()},
    )
    return out.truncated(window_end) if window_end is not None else out


def build_prefect_flow():
    """Thin @flow wrapper around ``run_campaign`` (requires prefect extra).

    Bars travel as a file path (Prefect caps serialized flow parameters);
    the task loads dev-truncated bars from that file inside the run.
    """
    from prefect import flow, task

    @task(retries=0)
    def _campaign_task(spec: CampaignSpec, proposals: tuple[CandidateProposal, ...],
                       bars_file: str, log_path: str = "") -> dict[str, Any]:
        result = run_campaign(
            spec,
            FakeHypothesisGenerator(list(proposals)),
            load_bars_json(Path(bars_file), window_end=spec.window_end),
            log_path=Path(log_path) if log_path else None,
        )
        return result.to_dict()

    @flow(log_prints=True)
    def autoresearch_flow(
        spec: CampaignSpec,
        proposals: tuple[CandidateProposal, ...],
        bars_file: str,
        log_path: str = "",
    ) -> dict[str, Any]:
        return _campaign_task(spec, proposals, bars_file, log_path)

    return autoresearch_flow


__all__ = [
    "ALLOWED_CANDIDATE_BUILTINS",
    "ArtifactMissingError",
    "BarsData",
    "CampaignResult",
    "CampaignSpec",
    "CandidateContractError",
    "CandidateProposal",
    "EXAMPLE_CANDIDATE_CODE",
    "EXAMPLE_V2_CANDIDATE_CODE",
    "FEATURE_CONTRACT_VERSION",
    "FeatureFrame",
    "LEGACY_FEATURE_CONTRACT_VERSION",
    "LIQUIDITY_MIN_PERIODS",
    "LIQUIDITY_WINDOW",
    "REALIZED_VOL_MIN_PERIODS",
    "REALIZED_VOL_WINDOW",
    "build_feature_frame",
    "candidate_contract_text_v2",
    "compute_dollar_volume",
    "compute_log_returns",
    "cross_sectional_pct_ranks",
    "rolling_mean_causal",
    "rolling_std_causal",
    "FORBIDDEN_CANDIDATE_PATTERNS",
    "GeneratorInfrastructureFailure",
    "SandboxUnavailable",
    "CandidateTimeout",
    "FakeHypothesisGenerator",
    "GeneratorContext",
    "GeneratorExhausted",
    "HermesHypothesisGenerator",
    "HypothesisGenerator",
    "TrialRecord",
    "build_prefect_flow",
    "load_bars_json",
    "write_bars_json",
    "build_prompt",
    "candidate_contract_text",
    "decide_verdict",
    "evaluate_candidate_code",
    "evaluate_incumbent",
    "evaluate_scores",
    "require_valid_candidate",
    "run_campaign",
    "run_hermes_candidate_via_proxy",
    "validate_candidate_code",
    "validate_candidate_contract",
    "wait_for_uds_socket",
]
