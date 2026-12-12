"""Qualify one candidate model against versioned fixtures (bounded, $0).

Runs at most ``--budget`` inference calls (default 6, hard cap 12 in
``advisorai.gateway.lifecycle.qualify_candidate``) for ``--candidate``
under a per-task ``--profile``, checking deterministic fixture
conditions (required substrings, JSON schema keys, latency) and
verifying every response is proven $0 — a priced or cost-unverified
response aborts the run immediately.  Writes a candidate report JSON
and a proposal markdown (promote / reject / more-data) comparing the
candidate with ``--incumbent`` and its ``--incumbent-baseline``
scorecard file when supplied.  The proposal is **not applied**: no
auto role reassignment, no route/config mutation, and the rollback
diff is printed in the proposal for a reviewed config change.

Live mode requires ``--live`` plus the explicit env gate
``ADVISORAI_RUN_MODEL_QUALIFICATION_LIVE=1``.  Live calls go through
the existing verified-free adapter per pinned model
(``build_free_first_gateway`` with ``max_retries=0`` so one budgeted
call is at most one provider dispatch), with credentials resolved by
name in-process via ``CredentialResolver`` scope ``DIRECT_LLM`` —
``secrets.env`` is parsed, never sourced, and no secret reaches output.

``--shadow`` additionally calls the incumbent per fixture and records
candidate/incumbent pairs as evidence only; candidate output is never
served in any mode.

Offline/library use (tests) passes a fake transport directly to
``advisorai.gateway.lifecycle.qualify_candidate``; this script is the
env-gated live entry point and refuses to run live calls without the
gate.  Output artefacts default to ``artifacts/model-qualification/``.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.gateway.lifecycle import (
    DEFAULT_QUALIFICATION_BUDGET,
    QUALIFICATION_HARD_CAP,
    TaskCategory,
    load_qualification_fixture_set,
    qualify_candidate,
)
from advisorai.integrations.factories import build_free_first_gateway
from advisorai.ports import GatewayRoute

_CREDENTIAL_REFS = ("ADVISORAI_LLM_API_KEY",)
_ROUTE_CONFIG_NAMES = (
    "ADVISORAI_LLM_PROVIDER",
    "ADVISORAI_LLM_MODEL",
    "ADVISORAI_LLM_BASE_URL",
)
LIVE_ENV_GATE = "ADVISORAI_RUN_MODEL_QUALIFICATION_LIVE"
DEFAULT_OUTPUT_DIR = Path("artifacts/model-qualification")


def load_direct_settings(path: Path) -> SecretSettings:
    """Resolve the DIRECT_LLM scope plus non-secret route names only."""

    resolver = CredentialResolver.from_env_file(path)
    scoped = resolver.resolve(CredentialScope.DIRECT_LLM)
    route_values = {
        name: value
        for name, value in load_env_file(path).items()
        if name in _ROUTE_CONFIG_NAMES and value.strip()
    }
    return SecretSettings.from_mapping({**route_values, **scoped})


def _live_transport(settings: SecretSettings, model_id: str):
    """One pinned verified-free adapter for ``model_id`` (no retries)."""

    route = GatewayRoute(
        provider=model_id, model=model_id, gateway="openrouter", schema_mode="text"
    )
    pinned_settings = settings.model_copy(update={"llm_model": model_id})
    adapter = build_free_first_gateway(
        pinned_settings,
        route,
        pinned_model=model_id,
        candidate_models=(model_id,),
        max_retries=0,
        overall_deadline_seconds=300.0,
    )
    return adapter.complete


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="candidate model id")
    parser.add_argument("--incumbent", default=None, help="incumbent model id (for baseline/proposal)")
    parser.add_argument(
        "--profile",
        choices=[c.value for c in TaskCategory],
        default="long-context",
        help="per-task capability profile (default: long-context)",
    )
    parser.add_argument("--budget", type=int, default=DEFAULT_QUALIFICATION_BUDGET,
                        help=f"candidate calls (default {DEFAULT_QUALIFICATION_BUDGET}, hard cap {QUALIFICATION_HARD_CAP})")
    parser.add_argument("--fixtures-file", type=Path, default=None,
                        help="versioned fixture-set JSON ({version, fixtures:[...]})")
    parser.add_argument("--incumbent-baseline", type=Path, default=None,
                        help="incumbent scorecard JSON (qual-matrix shape)")
    parser.add_argument("--shadow", action="store_true",
                        help="also call the incumbent per fixture; evidence only, never serves candidate output")
    parser.add_argument("--live", action="store_true",
                        help="make live verified-free calls (requires the env gate)")
    parser.add_argument("--secrets", type=Path,
                        default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")))
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--report-path", type=Path, default=None)
    parser.add_argument("--proposal-path", type=Path, default=None)
    args = parser.parse_args()

    if not args.live:
        raise SystemExit(
            "refusing to run without --live: live qualification calls require "
            f"--live plus {LIVE_ENV_GATE}=1 (library/tests pass a fake transport)"
        )
    if os.getenv(LIVE_ENV_GATE) != "1":
        raise SystemExit(f"refusing live qualification calls; set {LIVE_ENV_GATE}=1 explicitly")
    if args.budget > QUALIFICATION_HARD_CAP:
        raise SystemExit(f"--budget exceeds hard cap {QUALIFICATION_HARD_CAP} (refusing before any call)")

    settings = load_direct_settings(args.secrets)
    fixtures = None
    fixture_set_version = None
    if args.fixtures_file is not None:
        fixture_set_version, fixtures = load_qualification_fixture_set(args.fixtures_file)

    report = qualify_candidate(
        candidate_model_id=args.candidate,
        transport=_live_transport(settings, args.candidate),
        profile=args.profile,
        incumbent_model_id=args.incumbent,
        incumbent_transport=(
            _live_transport(settings, args.incumbent)
            if args.shadow and args.incumbent
            else None
        ),
        incumbent_baseline=args.incumbent_baseline,
        fixtures=fixtures,
        fixture_set_version=fixture_set_version or "qual-fixtures.v1",
        budget=args.budget,
        shadow=args.shadow,
        output_dir=args.output_dir,
        report_path=args.report_path,
        proposal_path=args.proposal_path,
    )
    print(json.dumps(report.to_dict(), sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
