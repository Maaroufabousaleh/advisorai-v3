"""Run one model-lifecycle pass (snapshot/diff/quarantine/report).

Offline (default): reads a saved ``GET /models`` payload JSON via
``--catalogue-file`` and/or a qual-matrix results JSON via
``--scorecard-input``.  No network, no credentials.

Live: ``--live`` additionally requires
``ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1``.  The catalogue is fetched
through the existing OpenAI-compatible transport
(``OpenAICompatibleGatewayAdapter.get_models_catalogue``, ``GET
/models``) with the API key resolved in-process by name via
``CredentialResolver`` scope ``DIRECT_LLM`` — ``secrets.env`` is parsed,
never sourced, and no secret value reaches output.  ``--live`` performs
exactly one catalogue GET and no inference calls.

Outputs (artefacts only; production routes are never modified):
dated JSONL snapshot, quarantine overlay, scorecard, weekly report
under ``artifacts/model-catalogue/`` (gitignored), plus the committed
summary at ``configs/models/model-catalogue-summary.json``.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from advisorai.config import CredentialResolver, CredentialScope, SecretSettings, load_env_file
from advisorai.gateway.lifecycle import (
    DEFAULT_SNAPSHOT_DIR,
    DEFAULT_SUMMARY_PATH,
    DEFAULT_TRACKED_FREE_MODELS,
    run_lifecycle,
)
from advisorai.integrations.factories import build_direct_gateway
from advisorai.ports import GatewayRoute

_CREDENTIAL_REFS = ("ADVISORAI_LLM_API_KEY",)
_ROUTE_CONFIG_NAMES = (
    "ADVISORAI_LLM_PROVIDER",
    "ADVISORAI_LLM_MODEL",
    "ADVISORAI_LLM_BASE_URL",
)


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


def _live_transport(settings: SecretSettings):
    route = GatewayRoute(
        provider=settings.llm_provider or "openrouter",
        model=settings.llm_model or "openrouter/free",
        gateway="openrouter",
        schema_mode="text",
    )
    adapter = build_direct_gateway(settings, route)
    return adapter.get_models_catalogue


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue-file", type=Path, default=None,
                        help="saved GET /models payload JSON (offline mode)")
    parser.add_argument("--scorecard-input", type=Path, default=None,
                        help="qual-matrix style results JSON")
    parser.add_argument("--live", action="store_true",
                        help="fetch the live catalogue via the existing transport")
    parser.add_argument("--secrets", type=Path,
                        default=Path(os.getenv("ADVISORAI_SECRETS_FILE", "secrets.env")))
    parser.add_argument("--snapshot-dir", type=Path, default=DEFAULT_SNAPSHOT_DIR)
    parser.add_argument("--summary-path", type=Path, default=DEFAULT_SUMMARY_PATH)
    parser.add_argument("--tracked", action="append", default=[],
                        help="tracked free model id (repeatable; defaults to the "
                             "free-route chain + router alias)")
    args = parser.parse_args()

    if args.live:
        if os.getenv("ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE") != "1":
            raise SystemExit(
                "refusing live catalogue fetch; set "
                "ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1 explicitly"
            )
        transport = _live_transport(load_direct_settings(args.secrets))
        catalogue_payload = None
    else:
        if args.catalogue_file is None:
            raise SystemExit("offline mode requires --catalogue-file (or use --live)")
        transport = None
        catalogue_payload = json.loads(args.catalogue_file.read_text(encoding="utf-8"))

    scorecard_payload = (
        json.loads(args.scorecard_input.read_text(encoding="utf-8"))
        if args.scorecard_input is not None
        else None
    )
    result = run_lifecycle(
        catalogue_payload=catalogue_payload,
        transport=transport,
        scorecard_payload=scorecard_payload,
        snapshot_dir=args.snapshot_dir,
        summary_path=args.summary_path,
        tracked_models=tuple(args.tracked) or DEFAULT_TRACKED_FREE_MODELS,
    )
    print(
        json.dumps(
            {
                "snapshot_at": result.snapshot.taken_at,
                "entry_count": len(result.snapshot.entries),
                "verified_free_count": len(result.snapshot.free_entries),
                "added": len(result.diff.added),
                "removed": len(result.diff.removed),
                "flips": [f.normalized_id for f in result.diff.flips],
                "quarantined": [
                    r["model_id"] for r in result.overlay["quarantined_routes"]
                ],
                "hot_swap": result.overlay["hot_swap"],
                "paths": {name: str(p) for name, p in result.paths.items()},
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
