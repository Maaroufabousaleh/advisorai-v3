"""Serve one model-lifecycle schedule (owner-run only; never in CI/tests).

Arms a single Prefect deployment schedule named in
``advisorai.orchestration.lifecycle.LIFECYCLE_SCHEDULES`` via
``flow.serve`` (blocking).  Run one process per flow, e.g.::

    .venv/bin/python scripts/serve_model_lifecycle.py --flow daily
    .venv/bin/python scripts/serve_model_lifecycle.py --flow weekly
    .venv/bin/python scripts/serve_model_lifecycle.py --flow monthly

``--dry-run`` prints the schedule specs (flow/deployment/cron/timezone)
as JSON and exits without serving anything.  Importing this module
arms nothing; tests assert the schedule objects only.
"""

from __future__ import annotations

import argparse
import json

from advisorai.orchestration.lifecycle import (
    SCHEDULES_BY_KEY,
    build_serve_specs,
    serve_lifecycle_flow,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--flow",
        choices=sorted(SCHEDULES_BY_KEY),
        default="weekly",
        help="lifecycle schedule to serve (default: weekly)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print schedule specs as JSON and exit (arms nothing)",
    )
    args = parser.parse_args()

    if args.dry_run:
        print(json.dumps(list(build_serve_specs()), sort_keys=True, indent=2))
        return 0

    spec = SCHEDULES_BY_KEY[args.flow]
    print(
        json.dumps(
            {
                "serving": args.flow,
                "deployment_name": spec.deployment_name,
                "cron": spec.cron,
                "timezone": spec.timezone,
            },
            sort_keys=True,
        )
    )
    serve_lifecycle_flow(args.flow)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
