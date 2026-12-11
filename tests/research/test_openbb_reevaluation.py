"""OpenBB re-evaluation evidence contract (2026-12-11 probe).

Offline by default: pins the head-to-head conclusions recorded in
``docs/evidence/openbb-probe-2026-12-11.json`` so docs and evidence cannot
drift apart silently. The live route runs only when openbb is installed in
the test environment *and* the operator opts in with
``ADVISORAI_OPENBB_LIVE=1``; it needs no credentials (SEC route is keyless).
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

EVIDENCE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "evidence"
    / "openbb-probe-2026-12-11.json"
)

HAS_OPENBB = importlib.util.find_spec("openbb") is not None
LIVE_OPT_IN = os.environ.get("ADVISORAI_OPENBB_LIVE") == "1"
needs_live_openbb = pytest.mark.skipif(
    not (HAS_OPENBB and LIVE_OPT_IN),
    reason="live OpenBB probe needs openbb installed and ADVISORAI_OPENBB_LIVE=1",
)


@pytest.fixture(scope="module")
def evidence() -> dict:
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def test_probe_was_keyless_and_isolated(evidence: dict) -> None:
    env = evidence["environment"]
    assert env["top_level_bundle_installed"] is False
    assert "no FRED_API_KEY" in env["credentials"]
    assert env["packages"]["openbb-sec"] == "2.0.0"
    assert "Apache-2.0" in env["licenses"]


def test_sec_values_agree_between_paths(evidence: dict) -> None:
    head = evidence["head_to_head_sec"]
    assert head["accession_sets_equal"] is True
    assert head["accepted_timestamps_equal"] is True
    direct = evidence["direct_probes"]["sec_direct_advisorai"]["accessions"]
    openbb_rows = evidence["openbb_probes"]["sec_company_filings_AAPL_form_type_10K_limit3"]["rows"]
    for row in openbb_rows:
        assert row["accession_number"] in direct
    assert head["examples"][0]["accession_number"] == "0000320193-26-000026"


def test_fred_route_is_credentialed(evidence: dict) -> None:
    fred = evidence["openbb_probes"]["fred_series_DGS10"]
    assert fred["ok"] is False
    assert "fred_api_key" in fred["error"]


def test_cboe_failed_on_both_paths(evidence: dict) -> None:
    # Upstream egress block, not an OpenBB-specific defect: neither path is
    # credited with options/historical coverage from this probe.
    assert evidence["openbb_probes"]["cboe_options_chains_SPY"]["ok"] is False
    assert evidence["direct_probes"]["cboe_direct_cdn_api"]["ok"] is False
    assert "403" in evidence["direct_probes"]["cboe_direct_cdn_api"]["error"]


def test_separated_verdicts_recorded(evidence: dict) -> None:
    verdicts = evidence["verdicts"]
    assert verdicts["framework"].startswith("INTEGRATES")
    assert verdicts["use_case"].startswith("DEFER")
    assert "use-case" in verdicts["prior_rejection_was"]


@needs_live_openbb
def test_live_sec_filings_keyless() -> None:
    from openbb import obb

    out = obb.sec.company_filings(symbol="AAPL", form_type="10-K", limit=1)
    assert out.provider == "sec"
    assert len(out.results) == 1
    row = out.results[0]
    assert row.accession_number.count("-") == 2
    assert row.accepted_date is not None
