"""Offline P06 forward-window scoring for the BTCUSDT candidate (no orders).

One command from a recorded shadow state to a verdict:

    python scripts/score_btc_forward.py \
        --state-dir /tmp/shadow-state \
        --snapshot-dir /tmp/btcusdt-snapshot \
        --forward-dir /tmp/btc-forward

Reads decisions.jsonl + fills.jsonl, rebuilds the qualified view, and scores
the pinned forward window (first signal 2026-12-04, 181 scored decisions
through 2027-06-02) with ``btc_scoring.score_window`` — the only accounting
allowed by Amendment 10/11. Prints a JSON verdict report:

- strategy vs buy-and-hold nets (bps), excess, turnover/trades, max
  drawdown (re-marked through the scorer itself, never re-implemented),
  per-year breakdown, cost-sensitivity grid (10/20/30 bps),
  abstention/quarantine/missed counts.
- PASS iff the window is complete and, at identical 20 bps costs,
  forward ``net_bps > 0`` AND ``net_bps > buy-and-hold net_bps`` with
  turnover within the pinned cap of 60 unit changes. Otherwise REJECT.
  The decision window never moves, but the valuation mark extends through
  the latest fill a window trade requires (T+2 under 01:30 recording),
  or a final-day trade could never score; both sides mark there together.
- INCOMPLETE (exit 2, never ACCEPT) while the window is still accruing or
  any traded fill is unobservable: names the missing dates / pending fills
  and the smallest next step. Fixture views are labeled fixture, never evidence.

No network, no credentials, no venue contact. Never computes on bars it did
not receive: the view loader proves a gapless handoff first (fail-closed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.research.btc_scoring import score_window  # noqa: E402
from advisorai.research.btc_shadow_log import first_open_after, load_view  # noqa: E402

WINDOW_START = "2026-12-04"
WINDOW_END = "2027-06-02"
WINDOW_DECISIONS = 181
TURNOVER_CAP = 60
PINNED_COSTS_BPS = "20"
COST_GRID = ("10", "20", "30")
MODEL_ID = "btc-tsmom-63d-longflat-v1"


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _bps(value: Decimal) -> float:
    return float((value - Decimal(1)) * Decimal(10_000))


def _horizon(dates: list[str], decisions: list[dict], fills: list[dict]
            ) -> tuple[str, dict[str, str | None]]:
    """Valuation horizon covering fill observability for every window trade.

    The decision window never moves, but a traded day's fill can print
    after the last decision (T+2 under 01:30 recording): the valuation
    mark must extend through the latest fill, or the scorer fails closed
    on the final trade forever. Returns the horizon date and pending
    fills (day -> expected fill date, None while no later bar exists).
    A traded day whose expected fill bar is already received but whose
    fill is unrecorded stays pending: the recorder must be re-run, the
    mark must not advance past the gap.
    """
    fills_by_date = {str(item["date"]): item for item in fills}
    horizon = WINDOW_END
    pending: dict[str, str | None] = {}
    position = 0
    for entry in sorted(decisions, key=lambda e: str(e["date"])):
        day = str(entry["date"])
        target = position if entry.get("abstained") else int(entry["signal"])
        if target == position:
            continue
        position = target
        fill = fills_by_date.get(day)
        if fill is not None:
            horizon = max(horizon, str(fill["fill_date"]))
        else:
            expected = first_open_after(dates, int(entry["recorded_at_ms"]))
            pending[day] = expected
            if expected is not None and expected in dates:
                horizon = max(horizon, expected)
    return horizon, pending


def _drawdown(view: tuple[dict, ...], decisions: list[dict], fills: list[dict],
              marks: list[str], costs_bps: str) -> tuple[float, list[str]]:
    """Max peak-to-trough drawdown (bps) by re-marking through the scorer."""
    peak = Decimal(1)
    worst = Decimal(0)
    skipped: list[str] = []
    for mark in marks:
        try:
            report = score_window(view=tuple(view), decisions=decisions,
                                  fills=fills, costs_bps=costs_bps, mark_date=mark)
        except ValueError:
            skipped.append(mark)
            continue
        if report.strategy_value > peak:
            peak = report.strategy_value
        draw = (report.strategy_value - peak) / peak if peak else Decimal(0)
        if draw < worst:
            worst = draw
    return float(worst * Decimal(10_000)), skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--snapshot-dir", required=True)
    parser.add_argument("--forward-dir", required=True)
    parser.add_argument("--out", default=None, help="Write JSON report here too.")
    args = parser.parse_args()

    state_dir = Path(args.state_dir)
    decisions = _read_jsonl(state_dir / "decisions.jsonl")
    fills = _read_jsonl(state_dir / "fills.jsonl")

    try:
        view = load_view(Path(args.snapshot_dir), Path(args.forward_dir))
    except ValueError as exc:
        print(json.dumps({"verdict": "INCOMPLETE", "reason": f"view rejected: {exc}"}, indent=1))
        return 2
    dates = sorted(str(row["date"]) for row in view)

    window_dates = [d for d in dates if WINDOW_START <= d <= WINDOW_END]
    window_decisions = [e for e in decisions
                        if WINDOW_START <= str(e["date"]) <= WINDOW_END]
    recorded = {str(e["date"]) for e in window_decisions}
    missing = [d for d in window_dates if d not in recorded]
    stray = sorted({str(e["date"]) for e in decisions} - set(recorded))
    horizon, pending = _horizon(dates, window_decisions, fills)
    received = dates[-1]
    complete = (not stray and not missing and not pending
                and len(window_dates) == WINDOW_DECISIONS
                and received >= horizon)

    counts = {
        "recorded": len(decisions),
        "abstained": sum(1 for e in decisions if e.get("abstained")),
        "missed": sum(1 for e in decisions if e.get("missed")),
        "fills": len(fills),
    }

    input_hashes = {
        "snapshot_manifest": _sha256(Path(args.snapshot_dir) / "manifest.json"),
        "forward_manifest": _sha256(Path(args.forward_dir) / "manifest.json"),
        "decisions": _sha256(state_dir / "decisions.jsonl"),
        "fills": _sha256(state_dir / "fills.jsonl"),
    }

    base: dict = {
        "model_id": MODEL_ID,
        "window": {"start": WINDOW_START, "end": WINDOW_END,
                   "decisions": WINDOW_DECISIONS, "turnover_cap": TURNOVER_CAP},
        "mark_date": horizon,
        "latest_received": received,
        "window_complete": complete,
        "missing_dates": missing,
        "stray_dates": stray,
        "pending_fills": pending,
        "counts": counts,
        "input_hashes": input_hashes,
    }

    if not complete:
        if stray:
            next_step = f"investigate out-of-window records {stray[0]} (never scored)"
        elif missing:
            next_step = f"record {missing[0]}"
        elif pending:
            day, expected = sorted(pending.items())[0]
            if expected is None:
                next_step = f"wait for the first bar after {day} (fill not yet observable)"
            else:
                next_step = f"re-run recording for {day} (its {expected} fill bar is received)"
        else:
            next_step = f"wait for bars through {horizon} (received {received})"
        base["verdict"] = "INCOMPLETE"
        base["reason"] = (
            f"forward window not scorable at horizon {horizon}: "
            f"{len(missing)} window dates without records, "
            f"{len(stray)} out-of-window records, "
            f"{len(pending)} traded days with unobservable fills; "
            f"smallest next step: {next_step}."
        )
        print(json.dumps(base, indent=1, sort_keys=True))
        if args.out:
            Path(args.out).write_text(json.dumps(base, indent=1, sort_keys=True) + "\n")
        return 2

    try:
        scored = score_window(view=view, decisions=window_decisions, fills=fills,
                              costs_bps=PINNED_COSTS_BPS, mark_date=horizon)
    except ValueError as exc:
        base["verdict"] = "INCOMPLETE"
        base["reason"] = f"scorer failed closed: {exc}"
        print(json.dumps(base, indent=1, sort_keys=True))
        if args.out:
            Path(args.out).write_text(json.dumps(base, indent=1, sort_keys=True) + "\n")
        return 2

    strategy_bps = _bps(scored.strategy_value)
    benchmark_bps = _bps(scored.benchmark_value)
    turnover = len(scored.executions)

    marks = [str(e["date"]) for e in window_decisions if str(e["date"]) <= horizon]
    if marks[-1] != horizon:
        marks.append(horizon)
    max_dd_bps, skipped_marks = _drawdown(view, window_decisions, fills, marks,
                                          PINNED_COSTS_BPS)

    cost_grid = {}
    for costs in COST_GRID:
        try:
            rep = score_window(view=view, decisions=window_decisions, fills=fills,
                               costs_bps=costs, mark_date=horizon)
            cost_grid[costs] = {"strategy_bps": _bps(rep.strategy_value),
                                "benchmark_bps": _bps(rep.benchmark_value)}
        except ValueError as exc:
            cost_grid[costs] = {"error": str(exc)}

    years: dict[str, dict] = {}
    for year in sorted({d[:4] for d in marks}):
        year_mark = min(horizon, f"{year}-12-31")
        if year_mark not in dates:
            year_mark = max(d for d in dates if d <= year_mark)
        try:
            rep = score_window(view=view, decisions=window_decisions, fills=fills,
                               costs_bps=PINNED_COSTS_BPS, mark_date=year_mark)
            years[year] = {"mark": year_mark, "strategy_bps": _bps(rep.strategy_value),
                           "benchmark_bps": _bps(rep.benchmark_value)}
        except ValueError as exc:
            years[year] = {"mark": year_mark, "error": str(exc)}

    passed = (strategy_bps > 0 and strategy_bps > benchmark_bps
              and turnover <= TURNOVER_CAP)
    base.update({
        "strategy_bps": strategy_bps,
        "benchmark_bps": benchmark_bps,
        "excess_bps": strategy_bps - benchmark_bps,
        "turnover": turnover,
        "trades": turnover,
        "max_drawdown_bps": max_dd_bps,
        "skipped_drawdown_marks": skipped_marks,
        "cost_sensitivity_bps": cost_grid,
        "per_year_bps": years,
        "benchmark_entry": scored.benchmark_entry_date,
        "verdict": "ACCEPT" if passed else "REJECT",
    })
    if not passed:
        base["reason"] = (
            "rejected: " +
            ("net_bps <= 0; " if strategy_bps <= 0 else "") +
            ("net_bps <= buy-and-hold; " if strategy_bps <= benchmark_bps else "") +
            (f"turnover {turnover} > cap {TURNOVER_CAP}; " if turnover > TURNOVER_CAP else "")
        ).rstrip("; ")
    print(json.dumps(base, indent=1, sort_keys=True))
    if args.out:
        Path(args.out).write_text(json.dumps(base, indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
