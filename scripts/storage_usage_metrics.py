"""Daily storage usage recorder + forecast (slice S12).

Walks the state root read-only (S0 walker, hashing off by default),
appends today's per-category sample to the ``storage`` ledger namespace
(idempotent per UTC day/category — a same-day re-run returns the prior
events, different bytes for a recorded day conflict loudly), then prints
the pure forecast over all recorded history as JSON.

With ``--dry-run`` nothing is appended: today's walk is forecast
in-memory against the recorded history. Forecasts with fewer than two
samples report explicit ``unknown`` — never fabricated days.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from advisorai.ledger import SqliteLedgers  # noqa: E402
from advisorai.resources.state_root import resolve_state_root  # noqa: E402
from advisorai.resources.storage_budget import StorageBudgetConfig  # noqa: E402
from advisorai.resources.storage_usage import (  # noqa: E402
    forecast_all,
    load_usage_history,
    record_from_state_root,
    samples_from_walk,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path, default=None)
    parser.add_argument(
        "--ledger-db",
        type=Path,
        default=None,
        help="SQLite ledger path (default: <state-root>/ledgers.sqlite3)",
    )
    parser.add_argument("--config", type=Path, default=REPOSITORY_ROOT / "configs/storage.yaml")
    parser.add_argument("--dry-run", action="store_true", help="walk + forecast, append nothing")
    parser.add_argument("--hash-duplicates", action="store_true", help="also hash files (slower)")
    args = parser.parse_args(argv)

    if args.state_root is None:
        resolution = resolve_state_root(repo_root=REPOSITORY_ROOT)
        root = resolution.path
    else:
        from dataclasses import replace

        root = args.state_root.expanduser().resolve()
        base = resolve_state_root(repo_root=REPOSITORY_ROOT)
        resolution = replace(
            base, path=root, source="explicit:--state-root", is_checkout_default=False
        )
    ledger_db = args.ledger_db or (root / "ledgers.sqlite3")
    config = StorageBudgetConfig.from_yaml(args.config)
    ledgers = SqliteLedgers(ledger_db)

    if args.dry_run:
        history = load_usage_history(ledgers)
        today = samples_from_walk(
            root, resolution=resolution, hash_duplicates=args.hash_duplicates
        )
        merged: dict[str, list] = {k: list(v) for k, v in history.items()}
        for sample in today:
            merged.setdefault(sample.category, []).append(sample)
        history = {k: tuple(v) for k, v in merged.items()}
        recorded = ()
    else:
        recorded = record_from_state_root(
            ledgers, root, resolution=resolution, hash_duplicates=args.hash_duplicates
        )
        history = load_usage_history(ledgers)

    forecasts = forecast_all(history, config)
    report = {
        "schema": "advisorai.storage-usage-metrics.v1",
        "dry_run": args.dry_run,
        "state_root": str(root),
        "state_root_source": resolution.source,
        "is_checkout_default": resolution.is_checkout_default,
        "ledger_db": str(ledger_db),
        "events_appended_or_returned": len(recorded),
        "history_days_by_category": {
            category: len(samples) for category, samples in sorted(history.items())
        },
        "forecasts": {k: v.to_dict() for k, v in sorted(forecasts.items())},
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
