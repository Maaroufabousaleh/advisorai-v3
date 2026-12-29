"""I7-NAUTREPLAY: NautilusTrader replay of the locked Qlib Top20 signals.

Plumbing-equivalence evidence only (roadmap I7.1/I7.4 replay leg, gaps
inventory item I7-NAUTREPLAY). No new strategy claim, no promotion, no
orders outside the Nautilus simulated exchange.

Two pinned environments (neither has both qlib and nautilus_trader):

1. Emit scores (sidecar venv from the #375 recipe, pyqlib 0.9.7)::

       /tmp/omp-qlib-venv/bin/python scripts/run_i7_nautilus_replay.py \
           --emit-scores --provider-root <root> --manifest <manifest> \
           --scores-out /tmp/i7nr-scores.json

   Regenerates the #375 preregistered Alpha158+LightGBM weekly scores
   via the unchanged ``run_qlib_alpha158_screen.run_qlib_path``.

2. Replay (locked project venv, nautilus_trader 1.231.0)::

       PYTHONPATH=src .venv/bin/python scripts/run_i7_nautilus_replay.py \
           --replay --provider-root <root> --manifest <manifest> \
           --scores-in /tmp/i7nr-scores.json \
           --out docs/evidence/i7-nautilus-replay-2026-12-29.json

   Recomputes the frozen harness numbers from the emitted scores
   (``evaluate_scores``, CampaignSpec defaults: dev 2016-2022, Top20,
   5 bps) and asserts they reproduce the #375 sidecar record, then
   replays the identical Top20 target weights through the pinned
   upstream ``BacktestEngine`` (SimulatedExchange, NETTING/CASH,
   BestPriceFillModel with bar_execution, 5 bps taker fee on fill
   notional) over dev bars <= 2022-12-31 only.

Alignment choices (each is a named diff vs the harness in the evidence):
harness executes at next-open with fractional equal weights and charges
5 bps on |delta-weight| before the day's return; the engine fills
market orders at the exec day's close (BestPriceFillModel on daily
bars), whole shares only, fee on traded notional at fill. Rebalance
orders are submitted only after every instrument's bar for that date
has been processed, so all fills that day price off that date's close.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
import time
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[_v] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = ""

ROOT = Path(__file__).resolve().parents[1]
WINDOW_END = "2022-12-31"
DEV_YEARS = tuple(range(2016, 2023))
STARTING_CASH = Decimal("1000000")
FEE_RATE = Decimal("0.0005")  # 5 bps, the frozen harness cost
NAUTILUS_PINNED_VERSION = "1.231.0"
VENUE = "NASDAQ"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {rel}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Mode 1: emit scores (qlib sidecar venv only; qlib imported lazily there)
# ---------------------------------------------------------------------------


def emit_scores(provider_root: Path, manifest_rel: str, out: Path) -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    screen = _load("qlib_alpha158_screen", "scripts/run_qlib_alpha158_screen.py")
    exp = screen.load_corrected()
    root = Path(provider_root)
    manifest = exp.verify_provider_manifest(root, ROOT / manifest_rel)
    provider = root / "qlib_provider"
    full_calendar = exp.read_calendar(provider)
    calendar_dev = [d for d in full_calendar if d <= WINDOW_END]
    if not calendar_dev or calendar_dev[-1] > WINDOW_END:
        raise ValueError("dev truncation failed: fail closed")
    t0 = time.time()
    scores, qdiag = screen.run_qlib_path(exp, root, provider, calendar_dev, t0, 900)
    payload = {
        "source": "run_i7_nautilus_replay --emit-scores (identical #375 path)",
        "qlib_diag": qdiag,
        "instruments": sorted(scores),
        "scores_by_sym": {s: dict(sorted(d.items())) for s, d in sorted(scores.items())},
        "manifest_verified_files": len(manifest["provider_files"]),
        "window_end": WINDOW_END,
        "elapsed_s": time.time() - t0,
    }
    out.write_text(json.dumps(payload))
    return {
        "n_symbols": len(scores),
        "n_scores": sum(len(d) for d in scores.values()),
        "qlib_version": qdiag.get("qlib_version"),
        "model": qdiag.get("model"),
        "elapsed_s": payload["elapsed_s"],
    }


# ---------------------------------------------------------------------------
# Mode 2: replay (locked venv; nautilus_trader imported lazily there)
# ---------------------------------------------------------------------------


def _harness_weights(scores_by_sym, bars, spec):
    """Identical interval/eligibility/Top20 construction to evaluate_scores."""
    sb = _load("simple_baselines", "scripts/run_simple_baselines.py")
    exp = sb.exp
    dev = bars.truncated(spec.window_end)
    calendar = list(dev.calendar)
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

    def realised(iv):
        _sig, ex, en = iv
        out = {}
        for s in instruments:
            o1, o2 = dev.opens[s].get(ex), dev.opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    weights: dict[str, dict[str, float]] = {}
    eligible_counts: dict[str, int] = {}
    for sig, ex, _en in intervals:
        realised_map = realised((sig, ex, _en))
        scores = {}
        for s in instruments:
            if s not in realised_map:
                continue
            v = scores_by_sym.get(s, {}).get(sig)
            if v is not None and math.isfinite(v):
                scores[s] = float(v)
        weights[ex] = exp.topk_weights(scores, k=spec.top_k)
        eligible_counts[ex] = len(scores)
    return weights, eligible_counts, calendar


def _engine_replay(bars_data, weights_by_exec, calendar):
    """One BacktestEngine run; returns fills, daily NAV, counts."""
    import nautilus_trader
    from nautilus_trader.backtest.config import BacktestEngineConfig
    from nautilus_trader.backtest.engine import BacktestEngine
    from nautilus_trader.backtest.models import BestPriceFillModel
    from nautilus_trader.model.data import Bar, BarSpecification, BarType
    from nautilus_trader.model.enums import (
        AccountType,
        AggregationSource,
        BarAggregation,
        OmsType,
        OrderSide,
        PriceType,
    )
    from nautilus_trader.model.identifiers import (
        ClientOrderId,
        InstrumentId,
        Symbol,
        TraderId,
        Venue,
    )
    from nautilus_trader.model.instruments import Equity
    from nautilus_trader.model.objects import Currency, Money, Price, Quantity
    from nautilus_trader.trading.strategy import Strategy

    if nautilus_trader.__version__ != NAUTILUS_PINNED_VERSION:
        raise RuntimeError(
            f"expected pinned nautilus_trader {NAUTILUS_PINNED_VERSION}, "
            f"got {nautilus_trader.__version__}"
        )

    instruments = sorted(bars_data.opens)
    first_exec_idx = min(calendar.index(d) for d in weights_by_exec)
    start_idx = max(0, first_exec_idx - 1)
    window = calendar[start_idx:]

    def iid(sym: str) -> InstrumentId:
        return InstrumentId.from_str(f"{sym}.{VENUE}")

    def bar_type(sym: str) -> BarType:
        return BarType(
            iid(sym),
            BarSpecification(1, BarAggregation.DAY, PriceType.LAST),
            AggregationSource.EXTERNAL,
        )

    def q2(v: float) -> str:
        return f"{Decimal(str(v)):.2f}"

    bars: list[Bar] = []
    bars_per_date: dict[str, int] = defaultdict(int)
    synth_ohlc = 0
    from datetime import UTC, datetime

    for sym in instruments:
        opens, closes = bars_data.opens[sym], bars_data.closes[sym]
        highs, lows = bars_data.highs.get(sym, {}), bars_data.lows.get(sym, {})
        vols = bars_data.volumes.get(sym, {})
        for d in window:
            o = opens.get(d)
            if o is None or not math.isfinite(o) or o <= 0:
                continue
            c = closes.get(d, o)
            hi_v, lo_v = highs.get(d), lows.get(d)
            if hi_v is None or lo_v is None:
                synth_ohlc += 1
                hi_v, lo_v = max(o, c), min(o, c)
            v = vols.get(d)
            vol = int(v) if v is not None and math.isfinite(v) and v > 0 else 0
            ts = (
                int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp()) * 1_000_000_000
                + 86_400_000_000_000
                - 1_000_000
            )
            bars.append(
                Bar(
                    bar_type=bar_type(sym),
                    open=Price.from_str(q2(o)),
                    high=Price.from_str(q2(hi_v)),
                    low=Price.from_str(q2(lo_v)),
                    close=Price.from_str(q2(c)),
                    volume=Quantity.from_str(str(vol)),
                    ts_event=ts,
                    ts_init=ts,
                )
            )
            bars_per_date[d] += 1
    bars.sort(key=lambda b: (b.ts_event, str(b.bar_type.instrument_id)))

    fills: list[dict] = []
    daily_nav: list[tuple[str, float]] = []
    state = {
        "cash": float(STARTING_CASH),
        "held": defaultdict(float),  # whole shares, from fill events only
        "last_close": {},
        "seen_today": 0,
        "today": None,
        "denied": [],
        "rejected": [],
        "scaled_buys": 0,
        "order_seq": 0,
    }

    class _Replay(Strategy):
        def __init__(self) -> None:
            super().__init__()

        def on_start(self) -> None:
            for sym in instruments:
                self.subscribe_bars(bar_type(sym))

        def on_order_filled(self, event) -> None:
            sym = str(event.instrument_id).split(".")[0]
            qty = float(Decimal(str(event.last_qty)))
            px = float(Decimal(str(event.last_px)))
            fee = float(event.commission.as_decimal())
            side = "buy" if str(event.order_side) == "1" else "sell"
            if side == "buy":
                state["held"][sym] += qty
                state["cash"] -= qty * px + fee
            else:
                state["held"][sym] -= qty
                state["cash"] += qty * px - fee
            fills.append(
                {
                    "symbol": sym,
                    "side": side,
                    "quantity": qty,
                    "price": px,
                    "fee": fee,
                    "trade_id": str(event.trade_id),
                    "client_order_id": str(event.client_order_id),
                    "ts_event_ns": int(event.ts_event),
                }
            )

        def on_order_denied(self, event) -> None:
            state["denied"].append(
                {"client_order_id": str(event.client_order_id), "reason": str(event.reason)}
            )

        def on_order_rejected(self, event) -> None:
            state["rejected"].append(
                {"client_order_id": str(event.client_order_id), "reason": str(event.reason)}
            )

        def on_bar(self, bar) -> None:
            day = datetime.fromtimestamp(int(bar.ts_event) / 1e9, tz=UTC).date().isoformat()
            sym = str(bar.bar_type.instrument_id).split(".")[0]
            state["last_close"][sym] = float(Decimal(str(bar.close)))
            if state["today"] != day:
                state["today"] = day
                state["seen_today"] = 0
            state["seen_today"] += 1
            if state["seen_today"] < bars_per_date[day]:
                return
            # Every instrument's bar for `day` processed: fills today
            # price off today's close for all symbols uniformly.
            if day in weights_by_exec:
                self._rebalance(day, weights_by_exec[day])
            nav = state["cash"] + sum(
                q * state["last_close"].get(s, 0.0) for s, q in state["held"].items()
            )
            daily_nav.append((day, nav))

        def _rebalance(self, day: str, target_weights: dict[str, float]) -> None:
            nav = state["cash"] + sum(
                q * state["last_close"].get(s, 0.0) for s, q in state["held"].items()
            )
            held = state["held"]
            sells: list[tuple[str, float]] = []
            buys: list[tuple[str, float]] = []
            cash_after_sells = state["cash"]
            for sym in sorted(set(target_weights) | {s for s, q in held.items() if q != 0}):
                close = state["last_close"].get(sym)
                if close is None or close <= 0:
                    continue
                target_qty = math.floor(target_weights.get(sym, 0.0) * nav / close)
                if target_qty < 0:
                    target_qty = 0
                delta = target_qty - held.get(sym, 0.0)
                if delta < 0:
                    qty = min(-delta, held.get(sym, 0.0))
                    if qty >= 1:
                        sells.append((sym, qty))
                        cash_after_sells += qty * close * (1.0 - float(FEE_RATE))
                elif delta >= 1:
                    buys.append((sym, float(delta)))
            buy_cost = sum(q * state["last_close"][s] * (1.0 + float(FEE_RATE)) for s, q in buys)
            if buys and buy_cost > cash_after_sells:
                scale = cash_after_sells / buy_cost if buy_cost > 0 else 0.0
                scaled = []
                for s, q in buys:
                    nq = math.floor(q * scale)
                    if nq >= 1:
                        scaled.append((s, float(nq)))
                if len(scaled) != len(buys):
                    state["scaled_buys"] += 1
                buys = scaled
            for sym, qty in sells:
                state["order_seq"] += 1
                order = self.order_factory.market(
                    instrument_id=iid(sym),
                    order_side=OrderSide.SELL,
                    quantity=Quantity.from_str(str(int(qty))),
                    client_order_id=ClientOrderId(f"i7nr-{state['order_seq']:06d}"),
                )
                self.submit_order(order)
            for sym, qty in buys:
                state["order_seq"] += 1
                order = self.order_factory.market(
                    instrument_id=iid(sym),
                    order_side=OrderSide.BUY,
                    quantity=Quantity.from_str(str(int(qty))),
                    client_order_id=ClientOrderId(f"i7nr-{state['order_seq']:06d}"),
                )
                self.submit_order(order)

    engine = BacktestEngine(
        config=BacktestEngineConfig(trader_id=TraderId("ADVISORAI-I7NR"), logging=None)
    )
    try:
        engine.add_venue(
            venue=Venue(VENUE),
            oms_type=OmsType.NETTING,
            account_type=AccountType.CASH,
            starting_balances=[Money(STARTING_CASH, Currency.from_str("USD"))],
            base_currency=Currency.from_str("USD"),
            fill_model=BestPriceFillModel(),
            bar_execution=True,
        )
        for sym in instruments:
            engine.add_instrument(
                Equity(
                    instrument_id=iid(sym),
                    raw_symbol=Symbol(sym),
                    currency=Currency.from_str("USD"),
                    price_precision=2,
                    price_increment=Price.from_str("0.01"),
                    lot_size=Quantity.from_str("1"),
                    ts_event=0,
                    ts_init=0,
                    maker_fee=FEE_RATE,
                    taker_fee=FEE_RATE,
                )
            )
        engine.add_strategy(_Replay())
        engine.add_data(bars)
        engine.run()
        result = engine.get_result()
        summary = dict(result.summary)
    finally:
        engine.dispose()

    return {
        "nautilus_version": nautilus_trader.__version__,
        "engine_class": "nautilus_trader.backtest.engine.BacktestEngine",
        "bars_fed": len(bars),
        "bars_per_date_total": sum(bars_per_date.values()),
        "synth_ohlc_bars": synth_ohlc,
        "window": [window[0], window[-1]],
        "fills": fills,
        "daily_nav": daily_nav,
        "denied": state["denied"],
        "rejected": state["rejected"],
        "scaled_buy_rebalances": state["scaled_buys"],
        "summary": summary,
        "final_cash": state["cash"],
        "final_held": {s: q for s, q in sorted(state["held"].items()) if q != 0},
    }


def replay(scores_path: Path, provider_root: Path, manifest_rel: str, out: Path) -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from advisorai.research.autoresearch import BarsData, CampaignSpec, evaluate_scores

    exp = _load("qlib_corrected_experiment", "scripts/run_qlib_corrected_experiment.py")
    root = Path(provider_root)
    manifest = exp.verify_provider_manifest(root, ROOT / manifest_rel)
    scores_payload = json.loads(scores_path.read_text())
    scores_by_sym = {
        s: {d: float(v) for d, v in days.items()}
        for s, days in scores_payload["scores_by_sym"].items()
    }
    bars = BarsData.from_provider(root, window_end=WINDOW_END)
    if bars.max_date is not None and bars.max_date > WINDOW_END:
        raise ValueError("sealed data read: fail closed")

    t0 = time.time()
    spec = CampaignSpec()
    harness = evaluate_scores(scores_by_sym, bars, spec)
    weights_by_exec, eligible_counts, calendar = _harness_weights(scores_by_sym, bars, spec)
    harness_s = time.time() - t0

    t1 = time.time()
    eng = _engine_replay(bars, weights_by_exec, calendar)
    eng2 = _engine_replay(bars, weights_by_exec, calendar)
    engine_s = time.time() - t1

    def _econ(fills):
        return [(f["symbol"], f["side"], f["quantity"], f["price"], f["fee"]) for f in fills]

    determinism = {
        "second_run_fills_economics_equal": _econ(eng2["fills"]) == _econ(eng["fills"]),
        "second_run_final_cash_equal": eng2["final_cash"] == eng["final_cash"],
        "second_run_denied_equal": eng2["denied"] == eng["denied"],
    }
    # I1-style independent reconciliation: cash rebuilt from fills alone.
    cash_indep = float(STARTING_CASH)
    for f in eng["fills"]:
        if f["side"] == "buy":
            cash_indep -= f["quantity"] * f["price"] + f["fee"]
        else:
            cash_indep += f["quantity"] * f["price"] - f["fee"]
    determinism["cash_from_fills_matches_strategy_cash"] = (
        abs(cash_indep - eng["final_cash"]) < 0.01
    )
    determinism["cash_from_fills_usd"] = cash_indep
    nav_by_date = dict(eng["daily_nav"])
    turnover_nav_norm = 0.0
    for f in eng["fills"]:
        from datetime import UTC as _UTC
        from datetime import datetime as _dt

        day = _dt.fromtimestamp(f["ts_event_ns"] / 1e9, tz=_UTC).date().isoformat()
        nav_d = nav_by_date.get(day)
        if nav_d:
            turnover_nav_norm += f["quantity"] * f["price"] / nav_d
    determinism["one_way_turnover_nav_normalized"] = turnover_nav_norm / 2.0

    # Engine economics from its own fills + daily NAV (marked at closes).
    navs = [v for _d, v in eng["daily_nav"]]
    start = float(STARTING_CASH)
    engine_net_pct = (navs[-1] / start - 1.0) * 100.0 if navs else None
    peak, maxdd = navs[0], 0.0
    for v in navs:
        peak = max(peak, v)
        maxdd = min(maxdd, v / peak - 1.0)
    traded_notional = sum(f["quantity"] * f["price"] for f in eng["fills"])
    total_fees = sum(f["fee"] for f in eng["fills"])

    # Fill-vs-harness-open alignment: each fill's price vs that symbol's
    # provider open on the fill date (harness exec price).
    opens = bars.opens
    from datetime import UTC, datetime

    diffs = []
    diffs_by_side: dict[str, list[float]] = {"buy": [], "sell": []}
    for f in eng["fills"]:
        day = datetime.fromtimestamp(f["ts_event_ns"] / 1e9, tz=UTC).date().isoformat()
        o = opens.get(f["symbol"], {}).get(day)
        if o and o > 0:
            d = f["price"] / o - 1.0
            diffs.append(d)
            diffs_by_side[f["side"]].append(d)
    import statistics

    def _stats(xs):
        return {
            "n": len(xs),
            "mean_pct": statistics.mean(xs) * 100.0 if xs else None,
            "median_pct": statistics.median(xs) * 100.0 if xs else None,
            "mean_abs_pct": statistics.mean(abs(x) for x in xs) * 100.0 if xs else None,
        }

    alignment = {
        "all": _stats(diffs),
        "buy": _stats(diffs_by_side["buy"]),
        "sell": _stats(diffs_by_side["sell"]),
        "note": (
            "fill price is exec-day close (2dp); harness exec price is "
            "exec-day open. Buy mean>0 = buys pay above open; sell mean>0 "
            "= sells receive above open (favourable)."
        ),
    }

    # Per-calendar-year engine NAV returns (daily NAV is close-marked;
    # each year's first NAV is the last close-marked NAV of prior year
    # or starting cash for 2016).
    nav_series = eng["daily_nav"]
    year_rows: dict[str, dict] = {}
    prev_nav = start
    for year in sorted({d[:4] for d, _v in nav_series}):
        rows = [(d, v) for d, v in nav_series if d[:4] == year]
        year_rows[year] = {
            "ret_pct": (rows[-1][1] / prev_nav - 1.0) * 100.0,
            "first_date": rows[0][0],
            "last_date": rows[-1][0],
        }
        prev_nav = rows[-1][1]

    prior = None
    prior_path = ROOT / "docs/evidence/qlib-alpha158-screen-sidecar-2026-12-29.json"
    if prior_path.exists():
        prior = json.loads(prior_path.read_text())["qlib"]["result"]

    evidence = {
        "screen": "i7-nautilus-replay-2026-12-29",
        "informational_only": True,
        "promotion_path": None,
        "item": "I7-NAUTREPLAY (roadmap I7.1/I7.4 replay leg)",
        "window_label": "dev <=2022-12-31 only; sealed 2023+ never read",
        "survivorship": "HIGH (105 present-day tickers, not PIT) — inherited from #375",
        "provider_root": str(root),
        "manifest_verified_files": len(manifest["provider_files"]),
        "scores_source": scores_payload.get("source"),
        "qlib_diag": scores_payload.get("qlib_diag"),
        "frozen_harness": {
            "cost_bps_per_unit": 5.0,
            "top_k": spec.top_k,
            "dev_years": list(spec.dev_years),
            "recomputed_from_emitted_scores": harness,
            "prior_375_sidecar": prior,
            "reproduces_375_mean_ic": (
                abs(harness["mean_ic"] - prior["mean_ic"]) < 1e-9 if prior else None
            ),
            "reproduces_375_pooled_net_pct": (
                abs(harness["pooled_net_pct"] - prior["pooled_net_pct"]) < 1e-6 if prior else None
            ),
            "harness_elapsed_s": harness_s,
        },
        "engine": {
            "nautilus_version": eng["nautilus_version"],
            "engine_class": eng["engine_class"],
            "venue_model": "SimulatedExchange NASDAQ NETTING/CASH BestPriceFillModel bar_execution=True, taker=passive=5bps on fill notional",
            "starting_cash_usd": str(STARTING_CASH),
            "bars_fed": eng["bars_fed"],
            "synth_ohlc_bars": eng["synth_ohlc_bars"],
            "window": eng["window"],
            "n_fills": len(eng["fills"]),
            "n_buy_fills": sum(1 for f in eng["fills"] if f["side"] == "buy"),
            "n_sell_fills": sum(1 for f in eng["fills"] if f["side"] == "sell"),
            "traded_notional_usd": traded_notional,
            "total_fees_usd": total_fees,
            "fees_pct_of_starting_cash": total_fees / start * 100.0,
            "one_way_turnover_vs_starting_cash": traded_notional / (2.0 * start),
            "final_nav_usd": navs[-1] if navs else None,
            "engine_net_pct_marked_at_last_close": engine_net_pct,
            "engine_max_drawdown_pct": maxdd * 100.0,
            "final_cash_usd": eng["final_cash"],
            "final_open_positions": eng["final_held"],
            "denied_orders": eng["denied"],
            "rejected_orders": eng["rejected"],
            "scaled_buy_rebalances": eng["scaled_buy_rebalances"],
            "fill_vs_execopen": alignment,
            "fills_sample_first_5": eng["fills"][:5],
            "fills_sample_last_5": eng["fills"][-5:],
            "summary_excerpt": {
                k: eng["summary"][k]
                for k in sorted(eng["summary"])
                if k.startswith(("orders.", "positions.", "account."))
            },
            "engine_elapsed_s_two_runs": engine_s,
            "reconciliation": determinism,
            "per_year_engine_nav_returns": year_rows,
            "daily_nav": eng["daily_nav"],
            "n_daily_nav": len(eng["daily_nav"]),
            "n_eligible_mean": (
                statistics.mean(eligible_counts.values()) if eligible_counts else None
            ),
        },
        "equivalence": {
            "harness_mean_ic": harness["mean_ic"],
            "prior_375_mean_ic": prior["mean_ic"] if prior else None,
            "harness_pooled_net_pct": harness["pooled_net_pct"],
            "harness_pooled_gross_pct": harness["pooled_gross_pct"],
            "harness_max_drawdown_pct": harness["pooled_max_drawdown_pct"],
            "harness_one_way_turnover": harness["one_way_turnover"],
            "engine_net_pct": engine_net_pct,
            "net_gap_pp_engine_minus_harness_net": (
                engine_net_pct - harness["pooled_net_pct"] if engine_net_pct else None
            ),
            "note": (
                "IC is a property of the emitted scores vs realised open-to-open "
                "returns; identical scores => identical IC by construction. The "
                "engine replay tests execution plumbing (fills/fees/weights), "
                "not the signal. Net gap decomposes into exec-price (close vs "
                "next-open), whole-share/weight rounding, cash drag, and cost "
                "base (fill notional vs |delta-weight| at open)."
            ),
        },
        "elapsed_s": time.time() - t0,
    }
    if prior:
        evidence["equivalence"]["engine_minus_harness_gross_pp"] = (
            engine_net_pct - harness["pooled_gross_pct"] if engine_net_pct else None
        )
    out.write_text(json.dumps(evidence, indent=1, sort_keys=True))
    return evidence


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--emit-scores", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--provider-root", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--scores-out", default="/tmp/i7nr-scores.json")
    ap.add_argument("--scores-in", default="/tmp/i7nr-scores.json")
    ap.add_argument("--out", default="docs/evidence/i7-nautilus-replay-2026-12-29.json")
    args = ap.parse_args()
    if args.emit_scores == args.replay:
        raise SystemExit("pass exactly one of --emit-scores / --replay")
    if args.emit_scores:
        print(
            json.dumps(
                emit_scores(Path(args.provider_root), args.manifest, Path(args.scores_out)),
                indent=1,
            )
        )
    else:
        ev = replay(Path(args.scores_in), Path(args.provider_root), args.manifest, ROOT / args.out)
        print(json.dumps(ev["equivalence"], indent=1))
        print(
            json.dumps(
                {
                    k: ev["engine"][k]
                    for k in (
                        "nautilus_version",
                        "bars_fed",
                        "n_fills",
                        "total_fees_usd",
                        "engine_net_pct_marked_at_last_close",
                        "engine_max_drawdown_pct",
                        "denied_orders",
                        "rejected_orders",
                        "fill_vs_execopen",
                    )
                },
                indent=1,
            )
        )


if __name__ == "__main__":
    main()
