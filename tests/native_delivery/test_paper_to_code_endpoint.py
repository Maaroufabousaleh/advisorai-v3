"""Paper-to-code endpoint demo: offline contract tests (no network/model).

Covers the consumer-visible safety contracts: preregistered bounds and
gate logic, exact-spec prompt, failure attribution taxonomy, host-side
reference scores + spec-fidelity comparison, and the env gate refusal.
The live run is gated behind ADVISORAI_RUN_PAPER_TO_CODE=1.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "paper_to_code_endpoint", ROOT / "scripts" / "run_paper_to_code_endpoint.py"
)
p2c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p2c)

_GATES = {
    "pooled_ic_min_attempt0": 0.03,
    "min_delta_vs_incumbent_mom12_1_pooled_ic": 0.005,
    "min_fold_wins_vs_ew": 4,
}


def test_bounds_are_preregistered_constants():
    assert p2c.MAX_DISPATCHES == 6
    assert p2c.MAX_LEGS == 2
    assert p2c.SPACING_SECONDS == 20.0
    assert p2c.PRIMARY_MODEL == "nvidia/nemotron-3.5-super-vl:free"


def test_spec_embeds_exact_v2_reversal_definition():
    spec = p2c.CANDIDATE_SPEC
    assert "def score(frame, symbol, idx)" in spec
    assert "realized_vol_20" in spec
    assert "-ret21 / vol" in spec
    assert "import math only" in spec


def test_prompt_embeds_exact_spec_and_single_write():
    prompt = p2c.build_hermes_prompt()
    assert p2c.CANDIDATE_SPEC in prompt
    assert "write_file tool exactly once" in prompt
    assert "/sandbox/candidate.py" in prompt


def test_gate_verdict_all_legs_required():
    keep = p2c.gate_verdict(0.04, 0.0179, 5, _GATES)
    assert keep["keep"] is True
    assert all(keep["legs"].values())
    # IC leg only
    assert p2c.gate_verdict(0.02, 0.01, 5, _GATES)["keep"] is False
    # delta leg only (IC above floor but too close to incumbent)
    v = p2c.gate_verdict(0.032, 0.03, 5, _GATES)
    assert v["legs"]["pooled_ic_ge_adjusted_min"] is True
    assert v["legs"]["delta_vs_incumbent_ge_min"] is False
    assert v["keep"] is False
    # fold leg only
    assert p2c.gate_verdict(0.04, 0.0179, 3, _GATES)["keep"] is False
    # missing IC fails closed
    assert p2c.gate_verdict(None, 0.0179, 7, _GATES)["keep"] is False


def test_reference_scores_match_hand_computation():
    closes = [100.0] * 21 + [90.0]  # idx 21: ret21 = -0.10
    vols = [0.02] * 22
    payload = {
        "calendar": [f"2020-01-{i + 1:02d}" for i in range(22)],
        "symbols": ("AAA",),
        "close": {"AAA": closes},
        "realized_vol_20": {"AAA": vols},
    }
    out = p2c.reference_scores(payload, [payload["calendar"][21]])
    assert abs(out["AAA"][payload["calendar"][21]] - 5.0) < 1e-12
    # insufficient history -> no score
    out0 = p2c.reference_scores(payload, [payload["calendar"][0]])
    assert out0["AAA"] == {}


def test_spec_fidelity_detects_deviation_and_extra():
    ref = {"AAA": {"2020-01-22": 5.0}}
    assert p2c.spec_fidelity({"AAA": {"2020-01-22": 5.0}}, ref)["match"] is True
    assert p2c.spec_fidelity({"AAA": {"2020-01-22": -5.0}}, ref)["match"] is False
    extra = p2c.spec_fidelity({"AAA": {"2020-01-22": 5.0, "2020-01-23": 1.0}}, ref)
    assert extra["match"] is False and extra["extra_candidate_scores"] == 1
    assert p2c.spec_fidelity({}, ref)["mismatches"] == 1


def test_failure_attribution_taxonomy():
    assert p2c.classify_failure("hermes", "endpoint_relay_not_ready")["category"] == "transport"
    assert p2c.classify_failure("hermes", "malformed_typed_json")["category"] == "adapter"
    assert p2c.classify_failure("hermes", "invalid_tool_arguments")["category"] == "model"
    assert p2c.classify_failure("candidate", "candidate_ast_invalid:x")["category"] == "model"
    assert p2c.classify_failure("sandbox", "sandbox_eval_failed:exit=1")["category"] == "sandbox"
    assert p2c.classify_failure("gate", "gate_legs_failed:['x']")["category"] == "gate"


def test_main_refuses_without_env_gate(monkeypatch, tmp_path):
    monkeypatch.delenv("ADVISORAI_RUN_PAPER_TO_CODE", raising=False)
    evidence = tmp_path / "should_not_exist.json"
    rc = p2c.main(["--evidence-out", str(evidence)])
    assert rc == 2
    assert not evidence.exists()


def test_campaign_gates_match_frozen_spec():
    pytest = __import__("pytest")

    pytest.importorskip("pydantic")
    gates = p2c.campaign_gates()
    assert gates["pooled_ic_min_attempt0"] == 0.03
    assert gates["min_delta_vs_incumbent_mom12_1_pooled_ic"] == 0.005
    assert gates["min_fold_wins_vs_ew"] == 4
    assert gates["window_end"] == "2022-12-31"
