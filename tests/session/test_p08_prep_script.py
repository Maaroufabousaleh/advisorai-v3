"""Black-box rehearsal: the P08 prep script stays runnable in both modes.

Default mode abstains cleanly; route mode exercises the approved LONG path
with cancel-to-clean. Both write a P10-shaped report with traceable ids.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(state_dir: Path, *args: str) -> dict:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if item
    )
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_p08_prep_session.py"), *args],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert (state_dir / "report.json").read_text(encoding="utf-8")
    return report


def test_prep_script_default_mode_abstains_cleanly(tmp_path):
    report = _run(tmp_path / "default", "--state-dir", str(tmp_path / "default"), "--cycles", "1")
    assert report["stage_counts"] == {"abstained": 2}
    assert report["route_stage_counts"] == {}
    assert report["order_ids"] == []
    assert report["end_outcome"] == "clean"
    assert report["leases_released"] is True
    assert report["strategy"].endswith("rehearsal only)")


def test_prep_script_route_mode_routes_and_closes_cleanly(tmp_path):
    report = _run(
        tmp_path / "route",
        "--state-dir",
        str(tmp_path / "route"),
        "--cycles",
        "1",
        "--route-cycles",
        "1",
    )
    assert report["stage_counts"] == {"abstained": 2}
    assert report["route_stage_counts"] == {"orders_routed": 1}
    assert len(report["order_ids"]) == 1
    assert report["route_cycles"][0]["reconciled"] is True
    assert report["end_outcome"] == "clean"
    assert report["leases_released"] is True


DESCRIPTOR = json.dumps(
    {
        "adapter_name": "btc-tsmom-63d-longflat-v1",
        "model_id": "btc-tsmom-63d-longflat-v1",
        "score_window": "forward",
        "formation_bars": 63,
    }
)


def _run_expect_failure(state_dir: Path, *args: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if item
    )
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_p08_prep_session.py"), *args],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode != 0, completed.stdout + completed.stderr
    return completed.stdout + completed.stderr


def test_prep_script_descriptor_stamped_non_approved(tmp_path):
    report = _run(
        tmp_path / "descriptor",
        "--state-dir",
        str(tmp_path / "descriptor"),
        "--cycles",
        "1",
        "--route-cycles",
        "1",
        "--strategy-descriptor",
        DESCRIPTOR,
    )
    assert report["strategy_descriptor"]["adapter_name"] == "btc-tsmom-63d-longflat-v1"
    assert report["strategy_descriptor"]["approval_status"].startswith("NON-APPROVED")
    assert report["route_phase_approval"].startswith("btc-tsmom-63d-longflat-v1")
    assert report["route_stage_counts"] == {"orders_routed": 1}
    assert report["end_outcome"] == "clean"


def test_prep_script_descriptor_claiming_approval_refused(tmp_path):
    output = _run_expect_failure(
        tmp_path / "bad-descriptor",
        "--state-dir",
        str(tmp_path / "bad-descriptor"),
        "--cycles",
        "1",
        "--strategy-descriptor",
        json.dumps({"adapter_name": "x", "model_id": "y", "approval_status": "APPROVED"}),
    )
    assert "P06 is open" in output


def test_prep_script_descriptor_alternate_approval_keys_refused(tmp_path):
    smuggled = [
        {"adapter_name": "x", "model_id": "y", "approved": True},
        {"adapter_name": "x", "model_id": "y", "approval": "granted"},
        {"adapter_name": "x", "model_id": "y", "authorized": "yes"},
        {"adapter_name": "x", "model_id": "y", "owner_approval": {"by": "owner"}},
        {
            "adapter_name": "x",
            "model_id": "y",
            "review": {"approval_status": "APPROVED"},
        },
    ]
    for index, descriptor in enumerate(smuggled):
        output = _run_expect_failure(
            tmp_path / f"bad-descriptor-{index}",
            "--state-dir",
            str(tmp_path / f"bad-descriptor-{index}"),
            "--cycles",
            "1",
            "--strategy-descriptor",
            json.dumps(descriptor),
        )
        assert "P06 is open" in output


def test_prep_script_descriptor_negative_approval_values_pass(tmp_path):
    report = _run(
        tmp_path / "negative-descriptor",
        "--state-dir",
        str(tmp_path / "negative-descriptor"),
        "--cycles",
        "1",
        "--strategy-descriptor",
        json.dumps(
            {
                "adapter_name": "reference-v1",
                "model_id": "reference",
                "approval_status": "proposed",
                "approved": False,
            }
        ),
    )
    assert report["strategy_descriptor"]["approval_status"].startswith("NON-APPROVED")
    assert report["end_outcome"] == "clean"


def test_prep_script_fault_without_route_cycles_refused(tmp_path):
    output = _run_expect_failure(
        tmp_path / "bad-fault",
        "--state-dir",
        str(tmp_path / "bad-fault"),
        "--cycles",
        "1",
        "--fault",
        "estop",
    )
    assert "--fault requires --route-cycles" in output


def test_prep_script_risk_reject_leg_rejects_explicitly(tmp_path):
    report = _run(
        tmp_path / "reject",
        "--state-dir",
        str(tmp_path / "reject"),
        "--cycles",
        "1",
        "--route-cycles",
        "1",
        "--risk-reject-cycles",
        "1",
    )
    assert report["reject_stage_counts"] == {"risk_rejected": 1}
    assert len(report["reject_cycles"]) == 1
    assert report["reject_cycles"][0]["reconciled"] is True
    assert report["reject_cycles"][0]["risk_decision_id"] is not None
    assert report["end_outcome"] == "clean"
    assert report["leases_released"] is True


def test_prep_script_unapproved_attempts_abstain_fail_closed(tmp_path):
    report = _run(
        tmp_path / "blocked",
        "--state-dir",
        str(tmp_path / "blocked"),
        "--cycles",
        "1",
        "--unapproved-attempts",
        "2",
    )
    assert len(report["blocked_attempts"]) == 2
    for attempt in report["blocked_attempts"]:
        assert attempt["stage"] == "abstained"
        assert any(reason.startswith("unapproved_strategy:") for reason in attempt["reasons"])
        assert attempt["order_ids"] == []
        assert attempt["reconciled"] is True
    assert report["end_outcome"] == "clean"


def test_prep_script_estop_fault_recovers_cleanly(tmp_path):
    report = _run(
        tmp_path / "estop",
        "--state-dir",
        str(tmp_path / "estop"),
        "--cycles",
        "1",
        "--route-cycles",
        "1",
        "--fault",
        "estop",
    )
    assert len(report["faults"]) == 1
    fault = report["faults"][0]
    assert fault["name"] == "estop"
    assert fault["detected"]["stage"] == "abstained"
    assert fault["recovery"]["stage"] == "orders_routed"
    assert fault["recovery"]["resumed_by"] == "owner"
    assert fault["reconciled"] is True
    assert report["end_outcome"] == "clean"


def test_prep_script_mismatch_fault_trips_and_resumes(tmp_path):
    report = _run(
        tmp_path / "mismatch",
        "--state-dir",
        str(tmp_path / "mismatch"),
        "--cycles",
        "1",
        "--route-cycles",
        "1",
        "--fault",
        "mismatch",
    )
    assert len(report["faults"]) == 1
    fault = report["faults"][0]
    assert fault["name"] == "mismatch"
    assert fault["detected"]["reconciled"] is False
    assert fault["detected"]["kill_switch_tripped"] is True
    assert fault["recovery"]["resumed_by"] == "owner"
    assert fault["reconciled"] is True
    assert report["end_outcome"] == "clean"


def test_prep_script_stale_fault_abstains_then_routes(tmp_path):
    report = _run(
        tmp_path / "stale",
        "--state-dir",
        str(tmp_path / "stale"),
        "--cycles",
        "1",
        "--route-cycles",
        "1",
        "--fault",
        "stale",
    )
    assert len(report["faults"]) == 1
    fault = report["faults"][0]
    assert fault["name"] == "stale"
    assert fault["detected"]["reasons"] == ["missing_closed_observation_data"]
    assert fault["recovery"]["stage"] == "orders_routed"
    assert fault["reconciled"] is True
    assert report["end_outcome"] == "clean"
