"""Mint one scoped local-endpoint agent token and store only its hash.

Usage:
    uv run --extra dashboard python scripts/make_local_token.py \
        --config configs/local-endpoint.tokens.json --name ci-fast \
        --aliases advisor-fast,advisor-standard --max-tier L3

The plaintext token is printed ONCE to stdout for the owner to store in a
protected secret manager; it is never logged and never written to disk.
The config file receives only the SHA-256 hash plus the token scope.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from advisorai.api.local_endpoint import (
    AgentToken,
    append_agent_token,
    generate_agent_token,
    hash_agent_token,
    load_agent_tokens,
)
from advisorai.gateway.tier_router import TierLevel


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mint a scoped local agent token")
    parser.add_argument("--config", required=True, help="hashed agent-token JSON file")
    parser.add_argument("--name", required=True, help="agent name for the token scope")
    parser.add_argument(
        "--aliases",
        default="advisor-auto,advisor-fast,advisor-standard",
        help="comma-separated logical aliases this token may call",
    )
    parser.add_argument("--max-tier", default="L2", help="highest tier the alias may reach")
    parser.add_argument(
        "--privacy-max",
        choices=("public", "restricted"),
        default="public",
        help="highest privacy class this token may reach",
    )
    parser.add_argument("--daily-budget", type=int, default=None, help="daily call budget")
    parser.add_argument(
        "--expires-days", type=int, default=None, help="token lifetime in days"
    )
    args = parser.parse_args(argv)

    config_path = Path(args.config)
    aliases = tuple(item.strip() for item in args.aliases.split(",") if item.strip())
    if not aliases:
        parser.error("--aliases must name at least one logical alias")
    try:
        max_tier = TierLevel.coerce(args.max_tier)
    except ValueError:
        parser.error(f"unknown tier {args.max_tier!r}")
    assert max_tier is not None

    if config_path.exists():
        try:
            existing = load_agent_tokens(config_path)
        except (OSError, ValueError) as exc:
            print(f"error: cannot read token config: {exc}", file=sys.stderr)
            return 2
        if any(token.name == args.name.strip() for token in existing):
            print(f"error: agent {args.name!r} already exists in {config_path}", file=sys.stderr)
            return 2

    plaintext = generate_agent_token()
    expires_at = None
    if args.expires_days is not None:
        if args.expires_days < 1:
            print("error: --expires-days must be positive", file=sys.stderr)
            return 2
        expires_at = datetime.now(UTC) + timedelta(days=args.expires_days)
    token = AgentToken(
        name=args.name,
        token_sha256=hash_agent_token(plaintext),
        allowed_aliases=aliases,
        allowed_tiers_max=max_tier,
        privacy_max=args.privacy_max,
        daily_budget=args.daily_budget,
        expires_at=expires_at,
    )
    try:
        append_agent_token(config_path, token)
    except (OSError, ValueError) as exc:
        print(f"error: cannot store token record: {exc}", file=sys.stderr)
        return 2

    print(plaintext, flush=True)
    print(
        "Store this token in your protected secret manager now; "
        "it will not be shown again. Only its hash was written to the config file.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
