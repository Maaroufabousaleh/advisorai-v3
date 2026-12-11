"""Build the bounded I7 Qlib equity universe dataset (research only, never redistributed).

Sources (single cached download each; raw files stay outside git under artifacts/):
- Prices: Yahoo Finance chart API (`query2.finance.yahoo.com/v8/finance/chart`),
  the same source family as the frozen SPY/TLT snapshot (#242). It publishes raw
  OHLC, adjusted close and split/dividend events separately, which is exactly the
  separation this dataset needs. Yahoo terms limit use to personal/research use and
  prohibit redistribution/scraping for commercial products -- hence raw+provider
  stay in gitignored artifacts/ and only hashes/aggregates are committed.
- Identity: SEC EDGAR `company_tickers_exchange.json` (current tickers -> CIK/name/
  exchange) plus EDGAR company-name search for delisted/former names. SEC data is
  US-government public information and carries no prices.

Stooq was evaluated first and rejected as the primary source (see the source
evaluation memo): per-ticker CSVs are behind a JavaScript proof-of-work gate since
2026, the bulk US daily file is 603 MB for all instruments, redistribution is
prohibited without consent, and it publishes only an adjusted series (no raw/adj
separation). Do not defeat its browser gate from scripts.

Dataset window (processed): 2010-01-01..2025-12-31 inclusive. The 2023-2025 slice
is a VIEWED retrospective window (already used by the #242 spike); nothing here
claims an untouched holdout.

Price-basis contract (never mix):
- `*_raw` columns are the Yahoo chart OHLC **as downloaded**: Yahoo has already
  split-adjusted them (verified: AAPL chart close 2020-08-28 is 124.81, not the
  ~499 traded pre-split) but has NOT dividend-adjusted them. They are not raw
  traded prices and must never be presented as such.
- `close_adj` is Yahoo's total-return (split+dividend) adjusted close, kept in a
  separate column. Provider OHLC adjusted fields are derived per-day as
  chart_OHLC * (close_adj/close_chart), i.e. only the dividend factor is applied
  on top of Yahoo's split-adjusted chart series (AAPL factor 0.9684 on
  2020-08-28; split events are recorded in the manifest from Yahoo events).
- Qlib provider fields open/high/low/close/vwap all use that adjusted basis
  coherently and the manifest labels the provider `price_basis` accordingly.
  `vwap` has no daily source and is set to close_adj (disclosed approximation,
  same convention as the #242 spike).
- `available_at` is the trading day's 16:00 America/New_York close, stored
  offset-aware. A bar dated t may only be used by features computed at/after it.

Survivorship: the list mixes present-day large caps with known delisted/acquired
and failed names to mitigate (not eliminate) bias. It is NOT point-in-time index
membership; see the memo. Residual bias is explicit and this dataset must not be
used for unbiased long-horizon performance claims.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import struct
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WINDOW_START = "2010-01-01"
WINDOW_END = "2025-12-31"
FIELDS = ("open", "high", "low", "close", "volume", "vwap")
NY = ZoneInfo("America/New_York")
UA = "AdvisorAI research research@example.invalid"

# (ticker, category, sec_name_hint). Categories: current | delisted | former_ticker
CURRENT = [
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "GOOGL",
    "META",
    "AVGO",
    "LLY",
    "JPM",
    "XOM",
    "UNH",
    "JNJ",
    "V",
    "MA",
    "PG",
    "HD",
    "CVX",
    "MRK",
    "ABBV",
    "COST",
    "PFE",
    "BAC",
    "KO",
    "PEP",
    "WMT",
    "DIS",
    "NFLX",
    "CSCO",
    "ADBE",
    "CRM",
    "ACN",
    "MCD",
    "ABT",
    "TXN",
    "QCOM",
    "INTC",
    "AMD",
    "ORCL",
    "IBM",
    "GE",
    "LOW",
    "CAT",
    "BA",
    "HON",
    "UPS",
    "MDT",
    "AMGN",
    "BKNG",
    "PLTR",
    "PANW",
    "CRWD",
    "SNOW",
    "UBER",
    "ABNB",
    "PYPL",
    "NOW",
    "AMAT",
    "LRCX",
    "KLAC",
    "MRVL",
    "CDNS",
    "SNPS",
    "FTNT",
    "ADI",
    "NXPI",
    "MCHP",
    "WDC",
    "STX",
    "NTAP",
    "ISRG",
    "REGN",
    "GILD",
    "MU",
    "ADSK",
    "INTU",
    "SBUX",
    "SHOP",
    "SPY",
    "QQQ",
    "TLT",
    "GLD",
    # Second tranche (added after Yahoo 404'd every delisted attempt; selection is
    # by recognisable large-cap liquidity only, never by observed returns):
    "UNP",
    "LMT",
    "RTX",
    "DE",
    "NEM",
    "FCX",
    "EOG",
    "SLB",
    "OXY",
    "KMB",
    "GIS",
    "STZ",
    "BIIB",
    "MRNA",
    "DXCM",
    "IDXX",
    "ZM",
    "DOCU",
    "TEAM",
    "DDOG",
    "MDB",
    "HUBS",
    "COP",
    "PSX",
]
# Known delisted (acquired / failed) names: (ticker, SEC company-name hint)
DELISTED = [
    ("TWTR", "Twitter"),
    ("ATVI", "Activision Blizzard"),
    ("CERN", "Cerner"),
    ("XLNX", "Xilinx"),
    ("MXIM", "Maxim Integrated"),
    ("CELG", "Celgene"),
    ("MON", "Monsanto"),
    ("ANDV", "Andeavor"),
    ("TWX", "Time Warner"),
    ("PXD", "Pioneer Natural Resources"),
    ("ANSS", "Ansys"),
    ("JNPR", "Juniper Networks"),
    ("WBA", "Walgreens Boots Alliance"),
    ("HES", "Hess"),
    ("SIVB", "Silicon Valley Bancorp"),
    ("FRC", "First Republic"),
    ("WCG", "WellCare Health Plans"),
]
# Former tickers whose successor trades under a new symbol. Yahoo typically
# redirects these to the successor series; the builder detects and excludes duplicates.
FORMER = [  # (former_ticker, successor, SEC name hint, rename_year)
    ("FB", "META", "Facebook", 2022),
    ("ANTM", "ELV", "Anthem", 2022),
    ("KORS", "CPRI", "Michael Kors", 2018),
    ("BLL", "BALL", "Ball Corporation", 2020),
    ("FISV", "FI", "Fiserv", 2024),
    ("GPS", "GAP", "Gap Inc", 2024),
]
UNIVERSE: list[tuple[str, str, str]] = (
    [(t, "current", t) for t in CURRENT]
    + [(t, "delisted", hint) for t, hint in DELISTED]
    + [(t, "former_ticker", hint) for t, _, hint, _ in FORMER]
)
FORMER_OF = {t: succ for t, succ, _, _ in FORMER}
RENAME_YEAR_OF = {t: yr for t, _, _, yr in FORMER}
ETFS = {"SPY", "QQQ", "TLT", "GLD"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download_cached(url: str, dest: Path, *, delay: float = 0.0) -> dict:
    """One download per destination; later runs reuse the cached file verbatim."""
    if dest.exists() and dest.stat().st_size > 0:
        return {
            "path": str(dest),
            "bytes": dest.stat().st_size,
            "sha256": sha256(dest),
            "cached": True,
            "url": url,
            "fetched_at": None,
        }
    dest.parent.mkdir(parents=True, exist_ok=True)
    if delay:
        time.sleep(delay)
    req = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "application/json,text/xml,*/*"}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed public endpoints
        data = resp.read()
    dest.write_bytes(data)
    return {
        "path": str(dest),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "cached": False,
        "url": url,
        "fetched_at": datetime.now(UTC).isoformat(),
    }


def parse_yahoo(payload: dict, ticker: str) -> tuple[list[dict], dict]:
    """Parse one Yahoo chart payload into window rows + corporate-action events.

    Rows keep raw and adjusted prices in separate fields. Null-close rows are
    dropped and counted; the caller records the count (never silently filled).
    """
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        err = ((payload.get("chart") or {}).get("error") or {}).get("description", "no result")
        raise ValueError(f"{ticker}: {err}")
    item = result[0]
    ts = item.get("timestamp") or []
    quote = (item.get("indicators") or {}).get("quote", [{}])[0]
    adj = ((item.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []
    events = item.get("events") or {}
    rows, dropped_null = [], 0
    for i, t in enumerate(ts):
        date = datetime.fromtimestamp(t, tz=UTC).astimezone(NY).strftime("%Y-%m-%d")
        if not (WINDOW_START <= date <= WINDOW_END):
            continue
        close_raw = quote.get("close", [])[i] if i < len(quote.get("close", [])) else None
        if close_raw is None:
            dropped_null += 1
            continue
        close_adj = adj[i] if i < len(adj) and adj[i] is not None else close_raw
        factor = (close_adj / close_raw) if close_raw else math.nan

        def f(key: str, idx: int = i) -> float | None:
            v = quote.get(key, [])[idx] if idx < len(quote.get(key, [])) else None
            return float(v) if v is not None else None

        close_local = datetime.fromtimestamp(t, tz=NY).replace(
            hour=16, minute=0, second=0, microsecond=0
        )
        rows.append(
            {
                "date": date,
                "open_raw": f("open"),
                "high_raw": f("high"),
                "low_raw": f("low"),
                "close_raw": float(close_raw),
                "volume": f("volume") or 0.0,
                "close_adj": float(close_adj),
                "adj_factor": factor,
                "available_at": datetime.combine(
                    close_local.date(), close_local.time(), tzinfo=NY
                ).isoformat(),
            }
        )
    rows.sort(key=lambda r: r["date"])
    splits = []
    for ets, ev in sorted((events.get("splits") or {}).items()):
        d = datetime.fromtimestamp(int(ets), tz=UTC).astimezone(NY).strftime("%Y-%m-%d")
        if WINDOW_START <= d <= WINDOW_END:
            splits.append(
                {
                    "date": d,
                    "numerator": ev.get("numerator"),
                    "denominator": ev.get("denominator"),
                    "splitRatio": ev.get("splitRatio"),
                }
            )
    divs = [d for d in (events.get("dividends") or {})]
    div_dates = [
        datetime.fromtimestamp(int(d), tz=UTC).astimezone(NY).strftime("%Y-%m-%d")
        for d in divs
        if WINDOW_START
        <= datetime.fromtimestamp(int(d), tz=UTC).astimezone(NY).strftime("%Y-%m-%d")
        <= WINDOW_END
    ]
    meta = {
        "dropped_null_close_rows": dropped_null,
        "split_events": splits,
        "dividend_event_count": len(div_dates),
        "dividend_first": div_dates[:1],
        "dividend_last": div_dates[-1:],
    }
    return rows, meta


def adjusted_ohlc(row: dict) -> dict[str, float]:
    """Provider-basis prices: raw OHLC scaled by this day's adj factor (coherent)."""
    k = row["adj_factor"]
    return {
        "open": (row["open_raw"] or row["close_raw"]) * k,
        "high": (row["high_raw"] or row["close_raw"]) * k,
        "low": (row["low_raw"] or row["close_raw"]) * k,
        "close": row["close_adj"],
        "volume": float(row["volume"]),
        "vwap": row["close_adj"],
    }


def write_provider(rows_by_ticker: dict[str, list[dict]], dest: Path) -> list[str]:
    """Qlib file-provider layout with NaN gap-fill so calendar alignment is exact.

    Unlike the #242 spike writer (contiguous packing), absent calendar dates
    inside a ticker's span are written as NaN, so a halted/missing day cannot
    shift later values onto wrong dates.
    """
    calendars = sorted({r["date"] for rows in rows_by_ticker.values() for r in rows})
    cal_index = {d: i for i, d in enumerate(calendars)}
    (dest / "calendars").mkdir(parents=True, exist_ok=True)
    (dest / "instruments").mkdir(parents=True, exist_ok=True)
    (dest / "calendars" / "day.txt").write_text("\n".join(calendars) + "\n")
    with open(dest / "instruments" / "all.txt", "w") as fh:
        for sym in sorted(rows_by_ticker):
            rows = rows_by_ticker[sym]
            fh.write(f"{sym}\t{rows[0]['date']}\t{rows[-1]['date']}\n")
    for sym, rows in rows_by_ticker.items():
        fdir = dest / "features" / sym.lower()
        fdir.mkdir(parents=True, exist_ok=True)
        start = cal_index[rows[0]["date"]]
        stop = cal_index[rows[-1]["date"]]
        series: dict[str, list[float]] = {f: [math.nan] * (stop - start + 1) for f in FIELDS}
        for row in rows:
            j = cal_index[row["date"]] - start
            adj = adjusted_ohlc(row)
            for f in FIELDS:
                series[f][j] = float(adj[f])
        for field, values in series.items():
            payload = struct.pack("<f", float(start)) + struct.pack(f"<{len(values)}f", *values)
            (fdir / f"{field}.day.bin").write_bytes(payload)
    return calendars


def coverage(rows_by_ticker: dict[str, list[dict]], calendar: list[str]) -> dict:
    per = {}
    for sym, rows in rows_by_ticker.items():
        dates = [r["date"] for r in rows]
        in_span = [d for d in calendar if dates[0] <= d <= dates[-1]]
        missing = sorted(set(in_span) - set(dates))
        per[sym] = {
            "rows": len(rows),
            "first": dates[0],
            "last": dates[-1],
            "duplicate_dates": len(dates) - len(set(dates)),
            "missing_vs_union_calendar_in_span": len(missing),
            "missing_sample_first10": missing[:10],
            "zero_volume_rows": sum(1 for r in rows if not r["volume"]),
            "nonpositive_close_rows": sum(1 for r in rows if r["close_raw"] <= 0),
            "nan_adj_factor_rows": sum(1 for r in rows if math.isnan(r["adj_factor"])),
        }
    return per


def sec_identity(base: Path) -> tuple[dict, dict]:
    rec = download_cached(
        "https://www.sec.gov/files/company_tickers_exchange.json",
        base / "sec" / "company_tickers_exchange.json",
    )
    payload = json.loads((base / "sec" / "company_tickers_exchange.json").read_text())
    fields = payload["fields"]
    mapping = {}
    for row in payload["data"]:
        d = dict(zip(fields, row, strict=False))
        mapping[str(d["ticker"]).upper()] = {
            "cik": str(d["cik"]).zfill(10),
            "name": d["name"],
            "exchange": d["exchange"],
        }
    return mapping, rec


def sec_name_lookup(base: Path, ticker: str, hint: str) -> dict:
    """Resolve a delisted/former name to a CIK via EDGAR company-name search (cached)."""
    q = urllib.parse.urlencode(
        {
            "action": "getcompany",
            "company": hint,
            "type": "",
            "dateb": "",
            "owner": "include",
            "count": 10,
            "output": "atom",
        }
    )
    dest = base / "sec" / "name" / f"{ticker}.xml"
    try:
        download_cached(f"https://www.sec.gov/cgi-bin/browse-edgar?{q}", dest, delay=0.12)
        text = dest.read_text(errors="replace")
        cik = re.search(r"<cik>(\d+)</cik>", text)
        name = re.search(r"<conformed-name>([^<]+)</conformed-name>", text)
        if cik:
            return {
                "cik": cik.group(1).zfill(10),
                "name": name.group(1) if name else None,
                "source": "edgar_company_name_search",
            }
    except Exception as exc:  # recorded, never fabricated
        return {
            "cik": None,
            "name": None,
            "source": "edgar_company_name_search_failed",
            "error": str(exc)[:200],
        }
    return {"cik": None, "name": None, "source": "edgar_company_name_search_no_match"}


def yahoo_url(ticker: str) -> str:
    p1 = int(datetime(2010, 1, 1, tzinfo=UTC).timestamp())
    p2 = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp())
    return (
        f"https://query2.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}"
        f"?period1={p1}&period2={p2}&interval=1d&events=div,split&includePrePost=false"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="artifacts/qlib-universe")
    ap.add_argument("--manifest-out", default="docs/evidence/qlib-universe-manifest.json")
    args = ap.parse_args()
    base = Path(args.base)
    (base / "raw").mkdir(parents=True, exist_ok=True)
    (base / "processed").mkdir(parents=True, exist_ok=True)

    sec_map, sec_rec = sec_identity(base)
    tickers: dict[str, dict] = {}
    rows_by: dict[str, list[dict]] = {}
    failures: list[dict] = []
    series_fingerprint: dict[str, str] = {}

    for ticker, category, hint in UNIVERSE:
        entry: dict = {
            "ticker": ticker,
            "category": category,
            "asset_type": "etf" if ticker in ETFS else "equity",
        }
        if category == "current":
            entry["sec"] = sec_map.get(ticker) or {"cik": None, "note": "not in SEC exchange file"}
        else:
            entry["sec"] = sec_name_lookup(base, ticker, hint)
            if category == "former_ticker":
                entry["successor_ticker"] = FORMER_OF[ticker]
        raw_path = base / "raw" / f"{ticker}.json"
        try:
            rec = download_cached(yahoo_url(ticker), raw_path, delay=0.1)
        except Exception as exc:
            failures.append({"ticker": ticker, "stage": "download", "error": str(exc)[:300]})
            entry["status"] = "failed_download"
            tickers[ticker] = entry
            continue
        entry["raw_download"] = {
            "bytes": rec["bytes"],
            "sha256": rec["sha256"],
            "cached_on_rerun": rec["cached"],
            "fetched_at": rec["fetched_at"],
            "url_template": "query2.finance.yahoo.com/v8/finance/chart/{ticker}?period1=2010-01-01&period2=2026-01-01&interval=1d&events=div,split",
        }
        try:
            payload = json.loads(raw_path.read_text())
            rows, meta = parse_yahoo(payload, ticker)
        except Exception as exc:
            failures.append({"ticker": ticker, "stage": "parse", "error": str(exc)[:300]})
            entry["status"] = "failed_parse"
            tickers[ticker] = entry
            continue
        if not rows:
            failures.append({"ticker": ticker, "stage": "empty", "error": "no rows in window"})
            entry["status"] = "failed_empty"
            tickers[ticker] = entry
            continue
        entry.update(meta)
        entry["status"] = "ok"
        entry["rows_in_window"] = len(rows)
        # processed CSV: raw and adjusted kept in separate columns
        ppath = base / "processed" / f"{ticker}.csv"
        with open(ppath, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(
                [
                    "date",
                    "open_raw",
                    "high_raw",
                    "low_raw",
                    "close_raw",
                    "volume",
                    "close_adj",
                    "adj_factor",
                    "available_at",
                ]
            )
            for r in rows:
                w.writerow(
                    [
                        r["date"],
                        r["open_raw"],
                        r["high_raw"],
                        r["low_raw"],
                        r["close_raw"],
                        r["volume"],
                        r["close_adj"],
                        r["adj_factor"],
                        r["available_at"],
                    ]
                )
        entry["processed_sha256"] = sha256(ppath)
        entry["processed_bytes"] = ppath.stat().st_size
        fp = hashlib.sha256(
            ",".join(f"{r['date']}:{r['close_adj']:.6f}" for r in rows).encode()
        ).hexdigest()
        series_fingerprint[ticker] = fp
        entry["close_adj_series_sha256"] = fp
        rows_by[ticker] = rows
        tickers[ticker] = entry

    # Former-ticker redirect detection: identical adjusted series to successor => exclude.
    excluded_duplicates = []
    for former, succ in FORMER_OF.items():
        if (
            former in rows_by
            and succ in rows_by
            and series_fingerprint.get(former) == series_fingerprint.get(succ)
        ):
            excluded_duplicates.append(former)
            tickers[former]["status"] = "excluded_former_ticker_redirect_duplicate"
            tickers[former]["duplicate_of"] = succ
            del rows_by[former]
    # A former ticker is only a valid historical series if it ENDS by its rename
    # year. Yahoo instead may return a post-rename successor series (FB) or a
    # series continuing past the rename under the old label (FISV): both invalid.
    excluded_spans_rename = []
    for former, rename_year in RENAME_YEAR_OF.items():
        if former in rows_by and rows_by[former][-1]["date"] > f"{rename_year}-12-31":
            excluded_spans_rename.append(former)
            tickers[former]["status"] = "excluded_former_ticker_series_spans_rename"
            tickers[former]["rename_year"] = rename_year
            tickers[former]["duplicate_of"] = FORMER_OF[former]
            del rows_by[former]

    import shutil

    provider = base / "qlib_provider"
    if provider.exists():
        shutil.rmtree(provider)
    calendars = write_provider(rows_by, provider)
    cov = coverage(rows_by, calendars)
    for sym, c in cov.items():
        tickers[sym]["coverage"] = c
    provider_files = {}
    for p in sorted(provider.rglob("*")):
        if p.is_file():
            provider_files[str(p.relative_to(base))] = {
                "bytes": p.stat().st_size,
                "sha256": sha256(p),
            }

    total_download = (
        sum(e.get("raw_download", {}).get("bytes", 0) for e in tickers.values()) + sec_rec["bytes"]
    )
    manifest = {
        "dataset": "qlib-universe-v1",
        "built_at_utc": datetime.now(UTC).isoformat(),
        "window": {
            "start": WINDOW_START,
            "end": WINDOW_END,
            "note": "2023-2025 is a VIEWED retrospective window; no untouched-holdout claim",
        },
        "price_source": {
            "name": "Yahoo Finance chart API v8 (query2.finance.yahoo.com)",
            "fields": "Yahoo chart OHLC (split-adjusted, dividend-unadjusted) + adjclose (total-return adjusted) + split/dividend events, interval=1d",
            "licence": "Personal/research use only; redistribution prohibited. Raw and provider "
            "files stay outside git (artifacts/); only hashes/aggregates committed.",
            "total_download_bytes_incl_sec_exchange": total_download,
        },
        "identity_source": {
            "name": "SEC EDGAR company_tickers_exchange.json + company-name search",
            "licence": "US government public information; no prices",
            "download": {
                "bytes": sec_rec["bytes"],
                "sha256": sec_rec["sha256"],
                "cached_on_rerun": sec_rec["cached"],
                "url": sec_rec["url"],
            },
        },
        "provider_price_basis": "adjusted_basis_coherent: open/high/low = yahoo_chart_ohlc*adj_factor (dividend factor only; chart already split-adjusted), close=vwap=close_adj (see docstring)",
        "available_at_semantics": "bar date t is available at t 16:00 America/New_York (offset-aware ISO)",
        "survivorship": {
            "method": "Present-day large caps + known delisted/acquired/failed names; NOT point-in-time index membership.",
            "residual_bias": "HIGH for long-horizon performance claims: constituents selected with hindsight. "
            "Former-ticker duplicates excluded when Yahoo redirects to successor series.",
            "excluded_former_ticker_redirect_duplicates": excluded_duplicates,
            "excluded_former_ticker_series_spans_rename": excluded_spans_rename,
            "delisted_attempted": len(DELISTED),
            "delisted_in_provider": sorted(
                t for t in rows_by if tickers[t]["category"] == "delisted"
            ),
            "delisted_note": "Yahoo chart returned HTTP 404 for every delisted ticker (see failures); "
            "no-key sources checked (Yahoo, Nasdaq API, Stooq gated) carried none. "
            "Survivorship bias therefore NOT mitigated by delisted coverage in v1.",
        },
        "universe_attempted": len(UNIVERSE),
        "universe_in_provider": sorted(rows_by),
        "universe_in_provider_count": len(rows_by),
        "calendar_days": len(calendars),
        "calendar_first_last": [calendars[0], calendars[-1]] if calendars else [],
        "failures": failures,
        "tickers": tickers,
        "provider_files": provider_files,
    }
    out = Path(args.manifest_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "attempted": len(UNIVERSE),
                "in_provider": len(rows_by),
                "failures": [(f["ticker"], f["stage"]) for f in failures],
                "excluded_duplicates": excluded_duplicates,
                "calendar_days": len(calendars),
                "total_download_bytes": total_download,
                "manifest": str(out),
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
