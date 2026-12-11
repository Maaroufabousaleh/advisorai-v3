"""Lightweight autoresearch loop (adapted methodology, decision memo
``docs/plans/autoresearch-evaluation-2026-12-11.md``).

Method only — no upstream code is vendored or imported. The loop reuses
existing AdvisorAI owners:

* frozen #276 harness accounting (``scripts/run_simple_baselines.py``,
  imported lazily by path, exactly as the paper-code demonstrator does);
* the demonstrator's AST candidate validator and bubblewrap Hermes
  launcher (the #294 loopback-proxy pattern), reused via the demonstrator
  module — candidate code never executes on the host except in the
  explicitly guarded in-process test path (same AST validation, restricted
  builtins, signal timeout);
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

import hashlib
import json
import math
import os
import signal
import threading
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[3]
_HERMES_ENV = "ADVISORAI_AUTORESEARCH_HERMES"
_NS = "autoresearch-v1"


class GeneratorExhausted(RuntimeError):
    """The hypothesis generator has no more proposals for this campaign."""


class CandidateTimeout(RuntimeError):
    """A candidate exceeded its per-trial execution timeout."""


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
            calendar=calendar, opens=cut(self.opens), closes=cut(self.closes)
        )
        if out.max_date is not None and out.max_date > window_end:  # pragma: no cover
            raise AssertionError("dev truncation failed")
        return out

    @classmethod
    def from_provider(cls, provider_root: Path, *, window_end: str) -> BarsData:
        """Load qlib-provider bars truncated to dev *before* series reads."""
        sb = _load_baselines()
        exp = sb.exp
        provider = Path(provider_root) / "qlib_provider"
        full_calendar = exp.read_calendar(provider)
        calendar = tuple(d for d in full_calendar if d <= window_end)
        instruments = exp.read_instruments(provider)
        opens = {
            s: exp.read_provider_series(provider, s, "open", list(calendar))
            for s in instruments
        }
        closes = {
            s: exp.read_provider_series(provider, s, "close", list(calendar))
            for s in instruments
        }
        return cls(calendar=calendar, opens=opens, closes=closes)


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
            "beat_ew": beat,
        }
    mean_ic = float(np.mean(all_ics)) if all_ics else None
    return {
        "mean_ic": mean_ic,
        "pooled_net_pct": float(pooled["comp_net_pct"]),
        "pooled_gross_pct": pooled.get("comp_gross_pct"),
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
        raise RuntimeError(f"hermes_failed:{record.get('failure')}")
    calls = record.get("upstream_calls_observed") or 1
    return CandidateProposal(
        hypothesis_summary="hermes_autoresearch_candidate",
        code=str(record["candidate_source"]),
        family="hermes",
        calls_used=int(calls),
    )


class HermesHypothesisGenerator:
    """Env-gated Hermes-backed generator behind the same port."""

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


def validate_candidate_code(code: str) -> str:
    """AST-validate with the demonstrator's allowlist (pure ``math`` only)."""
    return _load_demonstrator().validate_candidate_source(code)


class _Timeout:
    """SIGALRM deadline on the main thread; falls back to a no-op elsewhere."""

    def __enter__(self) -> _Timeout:
        self._armed = threading.current_thread() is threading.main_thread()
        self._prev = None
        if self._armed:

            def handler(signum, frame):  # noqa: ARG001
                raise CandidateTimeout("candidate_timeout")

            self._prev = signal.signal(signal.SIGALRM, handler)
            signal.setitimer(signal.ITIMER_REAL, self._seconds)
        return self

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    def __exit__(self, *exc: object) -> None:
        if self._armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self._prev)  # type: ignore[arg-type]


def evaluate_candidate_code(
    code: str,
    bars: BarsData,
    spec: CampaignSpec,
    *,
    hermes_venv: Path | None = None,
    hermes_clone: Path | None = None,
    work: Path | None = None,
) -> dict[str, dict[str, float | None]]:
    """Execute a candidate over dev-truncated bars; return the signal matrix.

    trusted-path/test mode (default): demonstrator AST validation, then
    in-process execution with restricted builtins and a hard signal
    timeout — candidate code only ever sees dev-truncated closes/calendar
    (the bars dict given to the sandbox runner). When ``hermes_venv``,
    ``hermes_clone`` and ``work`` are all supplied, the demonstrator's
    bwrap no-network runner is used instead (foundry posture).
    """
    dev = bars.truncated(spec.window_end)
    calendar = list(dev.calendar)
    sb = _load_baselines()
    signals = sb.signal_dates_iso(calendar, list(spec.dev_years))
    validate_candidate_code(code)

    if hermes_venv is not None and hermes_clone is not None and work is not None:
        demo = _load_demonstrator()
        record = demo.run_sandbox_evaluation(
            candidate_source=code,
            calendar=calendar,
            closes={s: dict(series) for s, series in dev.closes.items()},
            signals=signals,
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            work=work,
        )
        if record.get("status") != "completed":
            if "timeout" in str(record.get("failure")):
                raise CandidateTimeout(str(record.get("failure")))
            raise RuntimeError(f"sandbox_eval_failed:{record.get('failure')}")
        return {
            sym: {sig: row.get(sig) for sig in signals}
            for sym, row in (record.get("scores") or {}).items()
        }

    namespace: dict[str, Any] = {"__builtins__": dict(_SAFE_BUILTINS)}
    with _Timeout(spec.trial_timeout_seconds):
        exec(compile(code, "<candidate>", "exec"), namespace)  # noqa: S102 - AST-validated, restricted builtins
        score = namespace.get("score")
        if not callable(score):
            raise ValueError("candidate_score_missing")
        out: dict[str, dict[str, float | None]] = {}
        cal_idx = {d: i for i, d in enumerate(calendar)}
        for sym, series in dev.closes.items():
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
    return out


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
    """Keep iff trial-adjusted IC, min-delta vs incumbent, fold wins all pass."""
    adjusted = spec.adjusted_ic_min(trials_attempted)
    reasons: list[str] = []
    mean_ic = metrics.get("mean_ic")
    if mean_ic is None or float(mean_ic) < adjusted:
        reasons.append(f"ic_below_adjusted_min:{mean_ic}<{adjusted:.4f}")
    if incumbent_mean_ic is not None and mean_ic is not None:
        if float(mean_ic) < incumbent_mean_ic + spec.min_delta:
            reasons.append(
                f"ic_below_incumbent_plus_min_delta:{mean_ic}<"
                f"{incumbent_mean_ic + spec.min_delta:.4f}"
            )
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
        "Implement score(series, calendar, idx) -> float | None; import math only;",
        "pure function, no I/O/network/randomness; return None on insufficient data.",
        f"Keep bar: trial-adjusted IC >= {spec.ic_min} (tightens per trial), "
        f">= incumbent + {spec.min_delta}, fold wins >= {spec.min_fold_wins}.",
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
    hermes_venv: Path | None = None,
    hermes_clone: Path | None = None,
    sandbox_work: Path | None = None,
) -> CampaignResult:
    """Run a bounded campaign. No promotion action exists in this function."""
    if enable_promotion:
        raise ValueError("promotion_forbidden:autoresearch loop has no promotion authority")
    started = time.monotonic()
    created = created_at or datetime.now(UTC)
    incumbent = (
        dict(incumbent_metrics)
        if incumbent_metrics is not None
        else evaluate_incumbent(bars, spec)
    )
    promotions_before = registry.count("promotion") if registry is not None else 0
    records: list[TrialRecord] = []
    total_calls = 0
    stop_reason = "trial_budget"
    log_fh = log_path.open("a", encoding="utf-8") if log_path is not None else None
    try:
        while len(records) < spec.trial_budget:
            if time.monotonic() - started > spec.wall_budget_seconds:
                stop_reason = "wall_budget"
                break
            seed = spec.seeds[len(records) % len(spec.seeds)]
            context = GeneratorContext(
                prompt=build_prompt(spec, incumbent, tuple(records)),
                trial_index=len(records),
                seed=seed,
                incumbent=dict(incumbent),
                results=tuple(records),
            )
            try:
                proposal = generator.generate(context)
            except GeneratorExhausted:
                stop_reason = "generator_exhausted"
                break
            if total_calls + proposal.calls_used > spec.call_budget:
                stop_reason = "call_budget"
                break
            total_calls += proposal.calls_used

            trial_index = len(records)
            code_sha = hashlib.sha256(proposal.code.encode()).hexdigest()
            trial_started = time.monotonic()
            metrics: dict[str, Any] | None = None
            reasons: tuple[str, ...] = ()
            adjusted = spec.adjusted_ic_min(trial_index)
            incumbent_ic = incumbent.get("mean_ic")
            try:
                scores = evaluate_candidate_code(
                    proposal.code,
                    bars,
                    spec,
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
            records.append(record)
            if log_fh is not None:
                log_fh.write(json.dumps(record.to_dict(), sort_keys=True, default=str) + "\n")
                log_fh.flush()
            if registry is not None:
                _store_trial(registry, spec, record, proposal.code, metrics, created)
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
    if registry is not None:
        assert registry.count("promotion") == promotions_before, (
            "autoresearch loop must never write a PromotionDecision"
        )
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
            }
        ),
        encoding="utf-8",
    )


def load_bars_json(path: Path) -> BarsData:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return BarsData(
        calendar=tuple(data["calendar"]),
        opens={s: dict(row) for s, row in data["opens"].items()},
        closes={s: dict(row) for s, row in data["closes"].items()},
    )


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
            load_bars_json(Path(bars_file)),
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
    "BarsData",
    "CampaignResult",
    "CampaignSpec",
    "CandidateProposal",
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
    "decide_verdict",
    "evaluate_candidate_code",
    "evaluate_incumbent",
    "evaluate_scores",
    "run_campaign",
    "run_hermes_candidate_via_proxy",
    "validate_candidate_code",
]
