"""Local entry point for the canonical loopback gateway endpoint.

Binds ``127.0.0.1`` only (hard-locked in :mod:`advisorai.api.local_endpoint`).
Agent tokens are loaded from ``ADVISORAI_LOCAL_ENDPOINT_TOKENS`` (a JSON file
of hashed token records, see ``scripts/make_local_token.py``); the optional
``ADVISORAI_LOCAL_ENDPOINT_PORT`` / ``ADVISORAI_LOCAL_ENDPOINT_HOST`` /
``ADVISORAI_LOCAL_ENDPOINT_BUDGET_APPROVED`` environment variables configure
the bind.  Production delegate wiring (``PolicyGateway`` / ``TierRouter`` /
``DecisionModelPort`` / embedding provider) is a composition-root concern:
this entry point serves the fail-closed facade, so unconfigured aliases
answer with a typed ``503`` instead of calling any upstream.
"""

from __future__ import annotations

import os
from pathlib import Path

from .local_endpoint import (
    DEFAULT_LOCAL_PORT,
    create_local_endpoint_app,
    load_agent_tokens,
    run_local_endpoint,
    validate_loopback_host,
    validate_port,
)


def _port_from_environment() -> int:
    raw = os.getenv("ADVISORAI_LOCAL_ENDPOINT_PORT", "").strip()
    if not raw:
        return DEFAULT_LOCAL_PORT
    try:
        return validate_port(int(raw))
    except ValueError as exc:
        raise SystemExit(f"invalid ADVISORAI_LOCAL_ENDPOINT_PORT: {exc}") from exc


def build_app() -> object:
    tokens_path = os.getenv("ADVISORAI_LOCAL_ENDPOINT_TOKENS", "").strip()
    if not tokens_path:
        raise SystemExit(
            "ADVISORAI_LOCAL_ENDPOINT_TOKENS must name the hashed agent-token JSON file"
        )
    host = validate_loopback_host(os.getenv("ADVISORAI_LOCAL_ENDPOINT_HOST", "127.0.0.1"))
    port = _port_from_environment()
    try:
        tokens = load_agent_tokens(Path(tokens_path))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"cannot load local endpoint agent tokens: {exc}") from exc
    return create_local_endpoint_app(
        tokens=tokens,
        budget_approved=os.getenv("ADVISORAI_LOCAL_ENDPOINT_BUDGET_APPROVED", "0") == "1",
        host=host,
        port=port,
    )


def main() -> None:
    host = validate_loopback_host(os.getenv("ADVISORAI_LOCAL_ENDPOINT_HOST", "127.0.0.1"))
    port = _port_from_environment()
    run_local_endpoint(build_app(), host=host, port=port)


try:
    app: object = build_app() if os.getenv("ADVISORAI_LOCAL_ENDPOINT_TOKENS") else None
except SystemExit:  # pragma: no cover - keeps advisorai importable without env config
    app = None


if __name__ == "__main__":  # pragma: no cover
    main()
