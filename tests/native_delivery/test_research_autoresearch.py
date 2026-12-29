"""Autoresearch loop: offline tests with a fake generator + synthetic bars.

No real LLM/Hermes calls anywhere: the Hermes path is env-gated off and a
test asserts it stays off. Bars are tiny synthetic drift series walkable
on weekdays 2014-2022 (plus a 2023+ tail for the truncation guard).
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta

import pytest

from advisorai.research.autoresearch import (
    EXAMPLE_CANDIDATE_CODE,
    EXAMPLE_V2_CANDIDATE_CODE,
    FEATURE_CONTRACT_VERSION,
    ArtifactMissingError,
    BarsData,
    CampaignSpec,
    CandidateContractError,
    CandidateProposal,
    CandidateTimeout,
    FakeHypothesisGenerator,
    GeneratorInfrastructureFailure,
    SandboxUnavailable,
    build_feature_frame,
    build_prompt,
    candidate_contract_text_v2,
    cross_sectional_pct_ranks,
    decide_verdict,
    evaluate_candidate_code,
    load_bars_json,
    require_valid_candidate,
    run_campaign,
    run_hermes_candidate_via_proxy,
    validate_candidate_code,
    validate_candidate_contract,
    wait_for_uds_socket,
    write_bars_json,
)
from advisorai.research.registry import ResearchRegistry

GOOD_CODE = """
import math

def score(series, calendar, idx):
    if idx < 21:
        return None
    cur = series.get(calendar[idx])
    old = series.get(calendar[idx - 21])
    if cur is None or old is None or old <= 0 or not math.isfinite(cur):
        return None
    return cur / old - 1.0
"""

REVERSED_CODE = """
import math

def score(series, calendar, idx):
    if idx < 21:
        return None
    cur = series.get(calendar[idx])
    old = series.get(calendar[idx - 21])
    if cur is None or old is None or old <= 0 or not math.isfinite(cur):
        return None
    return -(cur / old - 1.0)
"""

CRASH_CODE = """
raise RuntimeError("boom")

def score(series, calendar, idx):
    return None
"""

TIMEOUT_CODE = """
def score(series, calendar, idx):
    try:
        while True:
            pass
    except Exception:
        return 0.0
"""


def _make_bars(seed: int = 7, n_syms: int = 30, extra_2023: bool = False) -> BarsData:
    """Weekday bars 2014-2022 with persistent per-symbol drift (momentum works)."""
    rng = random.Random(seed)
    calendar: list[str] = []
    day = date(2014, 1, 1)
    end = date(2024, 6, 28) if extra_2023 else date(2022, 12, 30)
    while day <= end:
        if day.weekday() < 5:
            calendar.append(day.isoformat())
        day += timedelta(days=1)
    syms = [f"S{i:02d}" for i in range(n_syms)] + ["SPY"]
    drifts = {
        s: -0.0015 + 0.003 * (i / max(1, n_syms - 1)) for i, s in enumerate(syms[:-1])
    }
    drifts["SPY"] = 0.0002
    opens: dict[str, dict[str, float]] = {}
    closes: dict[str, dict[str, float]] = {}
    for sym in syms:
        price = 100.0
        o_row: dict[str, float] = {}
        c_row: dict[str, float] = {}
        for d in calendar:
            price *= 1.0 + drifts[sym] + rng.gauss(0.0, 0.004)
            o_row[d] = price
            c_row[d] = price
        opens[sym] = o_row
        closes[sym] = c_row
    return BarsData(calendar=tuple(calendar), opens=opens, closes=closes)


def _spec(**kw) -> CampaignSpec:
    base = dict(
        trial_budget=10,
        call_budget=10,
        wall_budget_seconds=120.0,
        min_fold_wins=4,
        trial_timeout_seconds=5.0,
    )
    base.update(kw)
    return CampaignSpec(**base)


@pytest.fixture(scope="module")
def bars() -> BarsData:
    return _make_bars()


def test_keep_path_and_incumbent_replacement(bars):
    gen = FakeHypothesisGenerator(
        [CandidateProposal("21d momentum", GOOD_CODE, family="momentum")]
    )
    result = run_campaign(
        _spec(),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0, "pooled_net_pct": 0.0, "fold_wins_vs_ew": 0, "n_folds": 7},
    )
    assert len(result.records) == 1
    rec = result.records[0]
    assert rec.verdict == "keep", rec.reasons
    assert rec.metrics is not None and rec.metrics["mean_ic"] >= 0.03
    assert rec.metrics["fold_wins_vs_ew"] >= 4
    assert (result.incumbent or {})["mean_ic"] == rec.metrics["mean_ic"]  # replaced
    assert result.promoted is False and rec.promoted is False
    assert result.stop_reason == "generator_exhausted"


def test_discard_path_reversed_signal(bars):
    gen = FakeHypothesisGenerator(
        [CandidateProposal("anti-momentum", REVERSED_CODE, family="reversal")]
    )
    result = run_campaign(
        _spec(),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0, "pooled_net_pct": 0.0, "fold_wins_vs_ew": 0, "n_folds": 7},
    )
    rec = result.records[0]
    assert rec.verdict == "discard"
    assert rec.metrics is not None and rec.metrics["mean_ic"] < 0.03


def test_crash_is_counted_and_logged(bars, tmp_path):
    log = tmp_path / "campaign.jsonl"
    gen = FakeHypothesisGenerator([CandidateProposal("explodes", CRASH_CODE)])
    result = run_campaign(
        _spec(),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0},
        log_path=log,
    )
    rec = result.records[0]
    assert rec.verdict == "crash"
    assert "boom" in " ".join(rec.reasons)
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["verdict"] == "crash"
    assert rows[0]["trial_index"] == 0 and len(rows[0]["code_sha256"]) == 64


def test_timeout_verdict(bars):
    gen = FakeHypothesisGenerator([CandidateProposal("hangs", TIMEOUT_CODE)])
    result = run_campaign(
        _spec(trial_timeout_seconds=0.2),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0},
    )
    assert result.records[0].verdict == "timeout"


def test_trial_budget_stops(bars):
    gen = FakeHypothesisGenerator(
        [CandidateProposal(f"bad {i}", REVERSED_CODE) for i in range(5)]
    )
    result = run_campaign(
        _spec(trial_budget=2),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0},
    )
    assert [r.trial_index for r in result.records] == [0, 1]
    assert result.stop_reason == "trial_budget"


def test_call_budget_stops(bars):
    gen = FakeHypothesisGenerator(
        [CandidateProposal(f"bad {i}", REVERSED_CODE) for i in range(5)]
    )
    result = run_campaign(
        _spec(call_budget=1),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0},
    )
    assert len(result.records) == 1
    assert result.stop_reason == "call_budget"
    assert result.total_calls == 1
    assert gen.calls_made == 1  # budget checked BEFORE generation, no 2nd generate()


def test_min_delta_vs_incumbent(bars):
    # Same good candidate, but incumbent already within min_delta of it.
    probe = run_campaign(
        _spec(),
        FakeHypothesisGenerator([CandidateProposal("probe", GOOD_CODE)]),
        bars,
        incumbent_metrics={"mean_ic": 0.0},
    )
    cand_ic = probe.records[0].metrics["mean_ic"]
    gen = FakeHypothesisGenerator([CandidateProposal("clone", GOOD_CODE)])
    result = run_campaign(
        _spec(),
        gen,
        bars,
        incumbent_metrics={"mean_ic": cand_ic},  # delta = 0 < 0.005
    )
    rec = result.records[0]
    assert rec.verdict == "discard"
    assert any("min_delta" in r for r in rec.reasons)


def test_trial_adjusted_threshold_tightens():
    spec = _spec(ic_min=0.03, ic_tightening_per_trial=0.001)
    assert spec.adjusted_ic_min(0) == pytest.approx(0.03)
    assert spec.adjusted_ic_min(10) == pytest.approx(0.04)


def test_2023_truncation_guard():
    bars23 = _make_bars(extra_2023=True)
    spec = _spec()
    scores = evaluate_candidate_code(GOOD_CODE, bars23, spec)
    # candidate only ever saw dev dates
    assert scores
    for row in scores.values():
        assert all(d <= "2022-12-31" for d in row)
    result = run_campaign(
        spec,
        FakeHypothesisGenerator([CandidateProposal("mom", GOOD_CODE)]),
        bars23,
        incumbent_metrics={"mean_ic": 0.0},
    )
    metrics = result.records[0].metrics
    assert metrics["max_interval_end"] <= "2022-12-31"
    assert metrics["span"][1] <= "2022-12-31"


def test_no_promotion_and_registry_log(bars, tmp_path):
    registry = ResearchRegistry(tmp_path / "registry.sqlite")
    log = tmp_path / "campaign.jsonl"
    gen = FakeHypothesisGenerator(
        [
            CandidateProposal("mom", GOOD_CODE, family="momentum"),
            CandidateProposal("boom", CRASH_CODE),
        ]
    )
    result = run_campaign(
        _spec(),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0},
        registry=registry,
        log_path=log,
    )
    assert result.promoted is False
    assert registry.count("promotion") == 0
    assert registry.count("factor") == 2  # crash trial is logged too
    assert registry.count("experiment") == 2
    assert registry.count("validation") == 1  # keep only, approved=False inside
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert [r["verdict"] for r in rows] == ["keep", "crash"]
    assert all(r["promoted"] is False for r in rows)
    with pytest.raises(ValueError, match="promotion_forbidden"):
        run_campaign(
            _spec(), FakeHypothesisGenerator([]), bars, enable_promotion=True
        )


def test_hermes_env_gated_no_real_calls(tmp_path):
    with pytest.raises(RuntimeError, match="hermes_disabled"):
        run_hermes_candidate_via_proxy(
            prompt="x",
            work=tmp_path,
            secrets_path=tmp_path / "secrets.env",
            hermes_venv=tmp_path / "hv",
            litellm_venv=tmp_path / "lv",
            hermes_clone=tmp_path / "hc",
        )


def test_prompt_pattern():
    spec = _spec()
    prompt = build_prompt(spec, {"mean_ic": 0.05}, ())
    assert "# Autoresearch campaign" in prompt
    assert "| trial | verdict |" in prompt
    assert "score(series, calendar, idx)" in prompt


@pytest.fixture(scope="module")
def prefect_harness():
    import os

    os.environ.setdefault("PREFECT_TELEMETRY_ENABLED", "false")
    from prefect.testing.utilities import prefect_test_harness

    with prefect_test_harness(server_startup_timeout=180):
        yield


def test_prefect_wrapper_optional(bars, prefect_harness, tmp_path):
    from advisorai.research.autoresearch import build_prefect_flow, write_bars_json

    bars_file = tmp_path / "bars.json"
    write_bars_json(bars, bars_file)
    flow = build_prefect_flow()
    out = flow(
        _spec(trial_budget=1),
        (CandidateProposal("mom", GOOD_CODE),),
        str(bars_file),
    )
    assert out["promoted"] is False
    assert len(out["trials"]) == 1


def test_verdict_net_leg_ic_pass_net_lose_discards():
    spec = _spec()
    metrics = {
        "mean_ic": 0.09,
        "pooled_net_pct": -1.0,
        "ew_net_pct": 2.0,
        "fold_wins_vs_ew": 7,
    }
    verdict, reasons, _ = decide_verdict(metrics, 0.0, spec, 0)
    assert verdict == "discard"
    assert any("pooled_net_not_above_ew" in r for r in reasons)
    metrics["pooled_net_pct"] = 3.0
    verdict, reasons, _ = decide_verdict(metrics, 0.0, spec, 0)
    assert verdict == "keep" and reasons == ()


def test_verdict_min_delta_fail_closed_when_incumbent_ic_none():
    spec = _spec()
    metrics = {"mean_ic": 0.09, "pooled_net_pct": 3.0, "ew_net_pct": 2.0, "fold_wins_vs_ew": 7}
    verdict, reasons, _ = decide_verdict(metrics, None, spec, 0)
    assert verdict == "discard"
    assert any("incumbent_ic_missing" in r for r in reasons)


def test_timeout_is_baseexception_and_licit_try_except_still_times_out(bars):
    assert issubclass(CandidateTimeout, BaseException)
    assert not issubclass(CandidateTimeout, Exception)
    with pytest.raises(CandidateTimeout):
        evaluate_candidate_code(TIMEOUT_CODE, bars, _spec(trial_timeout_seconds=0.3))
    result = run_campaign(
        _spec(trial_timeout_seconds=0.3),
        FakeHypothesisGenerator([CandidateProposal("hangs", TIMEOUT_CODE)]),
        bars,
        incumbent_metrics={"mean_ic": 0.0},
    )
    assert result.records[0].verdict == "timeout"


def test_spawn_parent_wait_outwaits_bootstrap_plus_child_alarm():
    # Old parent deadline was trial_timeout+5: on a slow FS the spawn
    # bootstrap alone (~8.3s in CI #362) plus a 5s child alarm overran
    # it, mislabelling good candidates CandidateTimeout. The parent
    # wait must cover bootstrap + in-child alarm + teardown, while the
    # in-child alarm remains the authoritative timeout.
    from advisorai.research.autoresearch import _spawn_parent_wait_seconds

    assert _spawn_parent_wait_seconds(5.0) == 5.0 + 20.0 + 5.0
    assert _spawn_parent_wait_seconds(5.0) > 5.0 + 5.0
    assert _spawn_parent_wait_seconds(60.0) == 60.0 + 30.0 + 5.0
    assert _spawn_parent_wait_seconds(300.0) == 300.0 + 150.0 + 5.0
    assert _spawn_parent_wait_seconds(10.0) > _spawn_parent_wait_seconds(5.0)


def test_bwrap_mode_fail_closed_typed(bars):
    with pytest.raises(SandboxUnavailable):
        evaluate_candidate_code(GOOD_CODE, bars, _spec(), sandbox_mode="bwrap")
    with pytest.raises(ValueError, match="in-process eval removed"):
        evaluate_candidate_code(GOOD_CODE, bars, _spec(), sandbox_mode="inprocess")
    result = run_campaign(
        _spec(),
        FakeHypothesisGenerator([CandidateProposal("mom", GOOD_CODE)]),
        bars,
        incumbent_metrics={"mean_ic": 0.0},
        sandbox_mode="bwrap",
    )
    assert result.stop_reason == "sandbox_unavailable"
    assert result.records[0].verdict == "crash"
    assert "SandboxUnavailable" in " ".join(result.records[0].reasons)


def test_live_generator_forces_bwrap_no_subprocess_fallback(bars):
    class LiveGen:
        expected_calls_per_proposal = 1
        requires_bwrap_sandbox = True

        def generate(self, context):
            return CandidateProposal("live", GOOD_CODE)

    result = run_campaign(
        _spec(), LiveGen(), bars, incumbent_metrics={"mean_ic": 0.0}
    )
    assert result.stop_reason == "sandbox_unavailable"
    assert result.records[0].verdict == "crash"


def test_generator_exception_logged_and_campaign_survives(bars, tmp_path):
    class FlakyGen:
        expected_calls_per_proposal = 1
        requires_bwrap_sandbox = False

        def __init__(self):
            self.calls = 0

        def generate(self, context):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("generator exploded")
            if self.calls > 2:
                from advisorai.research.autoresearch import GeneratorExhausted

                raise GeneratorExhausted("done")
            return CandidateProposal("bad", REVERSED_CODE)

    log = tmp_path / "campaign.jsonl"
    result = run_campaign(
        _spec(), FlakyGen(), bars, incumbent_metrics={"mean_ic": 0.0}, log_path=log
    )
    assert [r.verdict for r in result.records] == ["crash", "discard"]
    assert result.records[0].family == "generator_error"
    assert "generator exploded" in " ".join(result.records[0].reasons)
    assert len(log.read_text().splitlines()) == 2


def test_registry_exception_logged_not_lost(bars, tmp_path):
    class BrokenRegistry:
        def count(self, record_type=None):
            return 0

        def store(self, record, *, record_type):
            raise RuntimeError("db on fire")

        def link(self, *args):
            pass

    log = tmp_path / "campaign.jsonl"
    result = run_campaign(
        _spec(),
        FakeHypothesisGenerator([CandidateProposal("bad", REVERSED_CODE)]),
        bars,
        incumbent_metrics={"mean_ic": 0.0},
        registry=BrokenRegistry(),
        log_path=log,
    )
    rec = result.records[0]
    assert rec.verdict == "discard"
    assert any("registry_store_failed" in r for r in rec.reasons)
    assert "registry_store_failed" in log.read_text()


def test_spec_validation_guards():
    with pytest.raises(ValueError, match="trial_timeout_seconds"):
        CampaignSpec(trial_timeout_seconds=0)
    with pytest.raises(ValueError, match="top_k"):
        CampaignSpec(top_k=0)
    with pytest.raises(ValueError, match="ic thresholds"):
        CampaignSpec(min_delta=-0.1)


def test_load_bars_json_truncating_loader(tmp_path):
    bars23 = _make_bars(extra_2023=True)
    path = tmp_path / "bars.json"
    write_bars_json(bars23, path)
    loaded = load_bars_json(path, window_end="2022-12-31")
    assert loaded.calendar[-1] <= "2022-12-31"
    assert all(d <= "2022-12-31" for row in loaded.closes.values() for d in row)

# ---------------------------------------------------------------------------
# Generator-interface fixes (campaign-1 #314 crash taxonomy)
# ---------------------------------------------------------------------------
DUNDER_CODE = """
import math

def score(series, calendar, idx):
    j = idx.__index__()
    if j < 21:
        return None
    cur = series.get(calendar[j])
    old = series.get(calendar[j - 21])
    if cur is None or old is None or old <= 0 or not math.isfinite(cur):
        return None
    return cur / old - 1.0
"""


def test_prompt_includes_validated_example_and_forbidden_patterns():
    prompt = build_prompt(_spec(), {"mean_ic": 0.01}, ())
    assert EXAMPLE_CANDIDATE_CODE.strip() in prompt
    assert "def score(series, calendar, idx)" in prompt
    assert "__index__" in prompt  # explicit forbidden-pattern surface
    assert "import math` only" in prompt
    # The example itself must pass both the static contract and the
    # demonstrator AST allowlist (policy unweakened).
    assert validate_candidate_contract(EXAMPLE_CANDIDATE_CODE) == ()
    assert validate_candidate_code(EXAMPLE_CANDIDATE_CODE) == EXAMPLE_CANDIDATE_CODE


def test_contract_validator_names_dunder_and_ast_policy_unweakened():
    missing = validate_candidate_contract(DUNDER_CODE)
    assert "dunder_attribute:__index__" in missing
    with pytest.raises(CandidateContractError, match="__index__"):
        require_valid_candidate(DUNDER_CODE)
    # The demonstrator allowlist still rejects dunders outright.
    with pytest.raises(ValueError, match="candidate_dunder_forbidden"):
        validate_candidate_code(DUNDER_CODE)


def test_dunder_candidate_rejected_predispatch_with_actionable_reason(bars):
    gen = FakeHypothesisGenerator([CandidateProposal("dunder fix", DUNDER_CODE)])
    result = run_campaign(_spec(), gen, bars, incumbent_metrics={"mean_ic": 0.0})
    rec = result.records[0]
    assert rec.verdict == "crash"
    assert any(
        "candidate_contract_violated:missing=" in r and "__index__" in r
        for r in rec.reasons
    )


def test_contract_validator_taxonomy_missing_elements():
    assert "score_symbol" in validate_candidate_contract("import math\n")
    assert "score_signature:expected_3_args" in validate_candidate_contract(
        "def score(series, calendar):\n    return None\n"
    )
    assert "import:numpy" in validate_candidate_contract(
        "import numpy\ndef score(series, calendar, idx):\n    return None\n"
    )
    assert "banned_name:open" in validate_candidate_contract(
        "def score(series, calendar, idx):\n    return open\n"
    )


def test_artifact_missing_records_structured_reason(bars):
    class ArtifactGen:
        expected_calls_per_proposal = 1
        requires_bwrap_sandbox = False
        calls = 0

        def generate(self, context):
            self.calls += 1
            if self.calls == 1:
                raise ArtifactMissingError(
                    missing=("candidate_file",), exit_code=0, completed=False
                )
            from advisorai.research.autoresearch import GeneratorExhausted

            raise GeneratorExhausted("done")

    result = run_campaign(_spec(), ArtifactGen(), bars, incumbent_metrics={"mean_ic": 0.0})
    assert [r.verdict for r in result.records] == ["crash"]
    reason = " ".join(result.records[0].reasons)
    assert "artifact_missing:missing=candidate_file" in reason
    assert "exit=0" in reason and "completed=False" in reason


def test_infrastructure_failure_stops_campaign_without_consuming_trial(bars):
    class RelayDownGen:
        expected_calls_per_proposal = 5
        requires_bwrap_sandbox = False
        calls = 0

        def generate(self, context):
            self.calls += 1
            raise GeneratorInfrastructureFailure(
                "loopback_relay_host_failed:uds_not_ready", kind="relay_uds_not_ready"
            )

    gen = RelayDownGen()
    result = run_campaign(_spec(), gen, bars, incumbent_metrics={"mean_ic": 0.0})
    assert result.records == ()  # no trial consumed
    assert result.stop_reason == "infrastructure_failed"
    assert result.total_calls == 0  # no call budget burned
    assert gen.calls == 1


def test_wait_for_uds_socket_bounded_and_exit_aware(tmp_path):
    import socket as _socket

    class FakeProc:
        def __init__(self, code):
            self._code = code

        def poll(self):
            return self._code

    uds = tmp_path / "proxy.sock"
    # Exited process: fail fast even if a stale socket file exists.
    srv = _socket.socket(_socket.AF_UNIX)
    srv.bind(str(uds))
    # Connect-probe readiness needs a LISTENING socket; bound-not-listening
    # is exactly the stale-file false-ready this guards against.
    srv.listen(4)
    try:
        assert wait_for_uds_socket(FakeProc(1), uds, timeout_seconds=5.0) is False
        assert wait_for_uds_socket(FakeProc(None), uds, timeout_seconds=5.0) is True
    finally:
        srv.close()
    # No socket, live process: bounded timeout, not an infinite wait.
    missing = tmp_path / "absent.sock"
    assert (
        wait_for_uds_socket(FakeProc(None), missing, timeout_seconds=0.2, poll_interval_seconds=0.05)
        is False
    )


def test_wait_for_uds_socket_stale_file_is_not_ready(tmp_path):
    import socket as _socket
    import time as _time

    class FakeProc:
        def poll(self):
            return None

    uds = tmp_path / "stale.sock"
    srv = _socket.socket(_socket.AF_UNIX)
    srv.bind(str(uds))  # bound, never listening: stale-file shape
    try:
        assert uds.is_socket()
        started = _time.monotonic()
        assert (
            wait_for_uds_socket(FakeProc(), uds, timeout_seconds=0.3, poll_interval_seconds=0.05)
            is False
        )
        assert _time.monotonic() - started < 3
    finally:
        srv.close()

def _load_campaign1():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "run_autoresearch_campaign1_fix", root / "scripts" / "run_autoresearch_campaign1.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_relay_start_retries_then_typed_infrastructure_failure(tmp_path):
    import socket as _socket

    mod = _load_campaign1()

    class FakeRelayProc:
        def __init__(self, code):
            self._code = code

        def poll(self):
            return self._code

        def terminate(self):
            self._code = 0

        def wait(self, timeout=None):
            return self._code

        def kill(self):
            proc_code = -9
            self._code = proc_code

    uds = tmp_path / "proxy.sock"
    spawns = {"n": 0}
    live_sockets = []

    def flaky_spawn():
        spawns["n"] += 1
        if spawns["n"] == 1:
            return FakeRelayProc(1)  # first relay dies instantly
        srv = _socket.socket(_socket.AF_UNIX)
        srv.bind(str(uds))
        srv.listen(4)  # connect-probe readiness needs a listener
        live_sockets.append(srv)
        return FakeRelayProc(None)

    try:
        proc = mod._start_relay_with_retry(
            spawn=flaky_spawn, uds_path=uds, attempts=3, per_attempt_seconds=2.0
        )
        assert proc.poll() is None and spawns["n"] == 2
    finally:
        for srv in live_sockets:
            srv.close()

    def dead_spawn():
        spawns["n"] += 1
        return FakeRelayProc(1)

    spawns["n"] = 0
    relay_log = tmp_path / "relay.log"
    relay_log.write_text("loopback_relay_failed:stub_boom\n", encoding="utf-8")
    with pytest.raises(GeneratorInfrastructureFailure) as excinfo:
        mod._start_relay_with_retry(
            spawn=dead_spawn,
            uds_path=tmp_path / "never.sock",
            attempts=3,
            per_attempt_seconds=0.2,
            log_path=relay_log,
        )
    assert excinfo.value.kind == "relay_uds_not_ready"
    assert spawns["n"] == 3  # bounded: exactly the attempt budget
    # Diagnostics ride the typed failure: per-attempt exits + relay log tail.
    assert "attempt1:exit=1" in str(excinfo.value)
    assert "attempt3:exit=1" in str(excinfo.value)
    assert "stub_boom" in str(excinfo.value)


def test_relay_start_crash_before_bind_typed_fast_with_log_tail(tmp_path):
    import subprocess as _subprocess
    import sys as _sys
    import time as _time

    mod = _load_campaign1()
    uds = tmp_path / "proxy.sock"
    log_path = tmp_path / "relay.log"
    log_path.write_text("", encoding="utf-8")
    spawns = {"n": 0}

    def crash_spawn():
        spawns["n"] += 1
        with log_path.open("a", encoding="utf-8") as fh:
            return _subprocess.Popen(
                [
                    _sys.executable,
                    "-c",
                    "import sys; print('stub_crash_before_bind', file=sys.stderr, "
                    "flush=True); sys.exit(3)",
                ],
                stdout=fh,
                stderr=_subprocess.STDOUT,
                text=True,
            )

    started = _time.monotonic()
    with pytest.raises(GeneratorInfrastructureFailure) as excinfo:
        mod._start_relay_with_retry(
            spawn=crash_spawn,
            uds_path=uds,
            attempts=3,
            per_attempt_seconds=5.0,
            log_path=log_path,
        )
    assert excinfo.value.kind == "relay_uds_not_ready"
    assert spawns["n"] == 3
    assert "attempt1:exit=3" in str(excinfo.value)
    assert "stub_crash_before_bind" in str(excinfo.value)
    # Exit-aware: three instant crashes resolve fast, not 3x5 s timeouts.
    assert _time.monotonic() - started < 10


def test_relay_start_stale_path_cleared_and_unremovable_typed(tmp_path):
    import socket as _socket

    mod = _load_campaign1()

    class FakeRelayProc:
        def poll(self):
            return None

    # Pre-existing stale regular file: verified cleanup clears it, spawn ok.
    uds = tmp_path / "proxy.sock"
    uds.write_text("stale", encoding="utf-8")
    live: list[_socket.socket] = []

    def good_spawn():
        srv = _socket.socket(_socket.AF_UNIX)
        srv.bind(str(uds))
        srv.listen(4)
        live.append(srv)
        return FakeRelayProc()

    try:
        proc = mod._start_relay_with_retry(
            spawn=good_spawn, uds_path=uds, attempts=1, per_attempt_seconds=2.0
        )
        assert proc.poll() is None
    finally:
        for srv in live:
            srv.close()

    # Unremovable path (a directory): typed-fast, spawn never called.
    blocked = tmp_path / "blocked.sock"
    blocked.mkdir()
    spawns = {"n": 0}

    def counting_spawn():
        spawns["n"] += 1
        return FakeRelayProc()

    with pytest.raises(GeneratorInfrastructureFailure) as excinfo:
        mod._start_relay_with_retry(
            spawn=counting_spawn, uds_path=blocked, attempts=3, per_attempt_seconds=0.2
        )
    assert excinfo.value.kind == "relay_stale_socket"
    assert spawns["n"] == 0


def _load_campaign2():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "run_autoresearch_campaign2", root / "scripts" / "run_autoresearch_campaign2.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_campaign2_families_exclude_liquidity_and_budgets_match_campaign1():
    mod = _load_campaign2()
    lowered = " ".join(mod.HYPOTHESIS_FAMILIES).lower()
    assert "liquidity" not in lowered
    assert "dollar-volume" not in lowered
    assert "short-term reversal" in mod.HYPOTHESIS_FAMILIES[0].lower()
    assert mod.CAMPAIGN_CALL_CAP == 40
    assert mod.PER_GENERATION_CALL_CAP == 5
    assert mod.PREREG_PATH.endswith("autoresearch-campaign2-preregistration-2026-12-11.md")


def test_campaign2_failure_taxonomy_mapping():
    mod = _load_campaign2()
    cf = mod.classify_failure
    assert cf(verdict="discard", metrics={"mean_ic": 0.01}, reasons=(), detail=None) == "evaluated"
    assert cf(verdict="discard", metrics={"mean_ic": None}, reasons=(), detail=None) == "model"
    assert cf(
        verdict="crash", metrics=None, reasons=(),
        detail={"failure_type": "ArtifactMissingError"},
    ) == "prompt"
    assert cf(
        verdict="crash", metrics=None, reasons=(),
        detail={"failure_type": "CandidateContractError"},
    ) == "contract"
    assert cf(
        verdict="crash", metrics=None,
        reasons=("candidate_contract_violated:missing=dunder_attribute:__index__",),
        detail=None,
    ) == "contract"
    assert cf(
        verdict="crash", metrics=None, reasons=(),
        detail={"failure_type": "GeneratorInfrastructureFailure"},
    ) == "infra"
    assert cf(
        verdict="crash", metrics=None, reasons=("SandboxUnavailable:bwrap_missing",),
        detail=None,
    ) == "infra"
    assert cf(
        verdict="crash", metrics=None,
        reasons=("generator_failed:RuntimeError:hermes_wall_time_budget_exceeded",),
        detail=None,
    ) == "model"
    assert cf(verdict="crash", metrics=None, reasons=("something_else",), detail=None) == "unclassified"

# ---------------------------------------------------------------------------
# v2 feature contract: causal FeatureFrame, PIT invariance, volume, compat
# ---------------------------------------------------------------------------
def _tiny_bars(n_days: int = 40, extra_future: bool = False) -> BarsData:
    calendar = [f"2020-01-{d:02d}" if d <= 31 else f"2020-02-{d - 31:02d}" for d in range(1, n_days + 1)]
    if extra_future:
        calendar += ["2020-03-01", "2020-03-02", "2020-03-03"]
    syms = ["AAA", "BBB", "CCC"]
    opens, highs, lows, closes, volumes = {}, {}, {}, {}, {}
    for j, sym in enumerate(syms):
        o, h, lo, c, v = {}, {}, {}, {}, {}
        price = 10.0 * (j + 1)
        for t, d in enumerate(calendar):
            price *= 1.01 if t < n_days else 5.0  # wild future if appended
            o[d] = price
            h[d] = price * 1.01
            lo[d] = price * 0.99
            c[d] = price
            v[d] = 100.0 * (j + 1) + t
        opens[sym], highs[sym], lows[sym], closes[sym], volumes[sym] = o, h, lo, c, v
    return BarsData(calendar=tuple(calendar), opens=opens, closes=closes, highs=highs, lows=lows, volumes=volumes)


def _prefix(rows, n):
    return tuple(row[:n] for row in rows.values())


def test_v2_shift_invariance_appended_future_does_not_change_past():
    base = _tiny_bars()
    extended = _tiny_bars(extra_future=True)
    f_base = build_feature_frame(base)
    f_ext = build_feature_frame(extended)
    n = len(base.calendar)
    for name in ("open", "high", "low", "close", "volume", "dollar_volume", "log_return", "realized_vol_20", "liquidity_20"):
        assert _prefix(f_ext.by_field(name), n) == _prefix(f_base.by_field(name), n), name
    for feat, rows in f_base.ranks.items():
        assert _prefix(f_ext.ranks[feat], n) == _prefix(rows, n), feat


def test_v2_truncation_at_idx_identical_to_full_prefix():
    bars = _tiny_bars()
    full = build_feature_frame(bars)
    for cut in (0, 5, 20, len(bars.calendar) - 1):
        cut_frame = build_feature_frame(bars, cutoff_idx=cut)
        assert cut_frame.calendar == full.calendar[: cut + 1]
        assert cut_frame.asof == cut_frame.calendar
        assert cut_frame.decision_idx == cut
        cut_frame.assert_pit()
        for name in ("close", "volume", "dollar_volume", "log_return", "realized_vol_20", "liquidity_20"):
            assert _prefix(cut_frame.by_field(name), cut + 1) == _prefix(full.by_field(name), cut + 1), name
        for feat, rows in full.ranks.items():
            assert _prefix(cut_frame.ranks[feat], cut + 1) == _prefix(rows, cut + 1), feat


def test_v2_pit_assert_rejects_rows_after_decision_idx():
    full = build_feature_frame(_tiny_bars())
    with pytest.raises(AssertionError, match="PIT violation"):
        full.assert_pit(5)


def test_v2_rank_correctness_tiny_fixture_with_ties():
    by_sym = {
        "AAA": (10.0, 20.0),
        "BBB": (20.0, 20.0),
        "CCC": (30.0, 30.0),
    }
    ranks = cross_sectional_pct_ranks(by_sym)
    assert ranks["AAA"] == (0.0, 0.25)
    assert ranks["BBB"] == (0.5, 0.25)
    assert ranks["CCC"] == (1.0, 1.0)
    assert cross_sectional_pct_ranks({"AAA": (None, 5.0)})["AAA"] == (None, 0.5)


def test_v2_feature_values_and_min_periods():
    frame = build_feature_frame(_tiny_bars())
    assert frame.version == FEATURE_CONTRACT_VERSION == 2
    assert frame.dollar_volume["AAA"][0] == pytest.approx(frame.closes["AAA"][0] * frame.volumes["AAA"][0])
    assert frame.log_return["AAA"][0] is None
    assert frame.log_return["AAA"][1] == pytest.approx(0.009950331853168082)  # log(1.01)
    assert frame.realized_vol_20["AAA"][19] is None
    assert frame.realized_vol_20["AAA"][20] is not None
    assert frame.liquidity_20["AAA"][18] is None
    assert frame.liquidity_20["AAA"][19] is not None
    assert set(frame.ranks) == {"open", "high", "low", "close", "volume", "dollar_volume", "log_return", "realized_vol_20", "liquidity_20"}
    for rows in frame.ranks.values():
        for row in rows.values():
            assert all(v is None or 0.0 <= v <= 1.0 for v in row)


def test_v2_spec_validation_and_prompt_selection():
    with pytest.raises(ValueError, match="feature_contract_version"):
        CampaignSpec(feature_contract_version=3)
    assert CampaignSpec().feature_contract_version == 1
    v2_prompt = build_prompt(_spec(feature_contract_version=2), {"mean_ic": 0.01}, ())
    assert "score(frame, symbol, idx)" in v2_prompt
    assert "realized_vol_20" in v2_prompt
    v1_prompt = build_prompt(_spec(), {"mean_ic": 0.01}, ())
    assert "score(series, calendar, idx)" in v1_prompt
    assert validate_candidate_contract(EXAMPLE_V2_CANDIDATE_CODE) == ()
    assert validate_candidate_code(EXAMPLE_V2_CANDIDATE_CODE) == EXAMPLE_V2_CANDIDATE_CODE
    assert "score(frame, symbol, idx)" in candidate_contract_text_v2()


def test_v2_no_new_candidate_imports_widened():
    numpy_code = "import numpy\n\ndef score(frame, symbol, idx):\n    return None\n"
    assert "import:numpy" in validate_candidate_contract(numpy_code)
    with pytest.raises(ValueError, match="candidate_import_forbidden"):
        validate_candidate_code(numpy_code)
    pandas_code = "import pandas\n\ndef score(frame, symbol, idx):\n    return None\n"
    with pytest.raises(ValueError, match="candidate_import_forbidden"):
        validate_candidate_code(pandas_code)


def test_v2_bwrap_fail_closed_no_legacy_fallback(bars):
    # Missing bwrap deps (venv/clone/work) still fail closed typed —
    # never a subprocess or legacy-closes fallback for live v2 candidates.
    with pytest.raises(SandboxUnavailable, match="sandbox_unavailable:v2 bwrap"):
        evaluate_candidate_code(
            EXAMPLE_V2_CANDIDATE_CODE, bars, _spec(feature_contract_version=2), sandbox_mode="bwrap"
        )


def test_v2_bwrap_matches_subprocess_when_available(bars, tmp_path):
    import shutil
    import sys
    from pathlib import Path

    if shutil.which("bwrap") is None:
        pytest.skip("bwrap not available")
    hermes_venv = Path(sys.executable).absolute().parents[1]
    if not (hermes_venv / "bin" / "python").is_file():
        pytest.skip("no venv python for bwrap child")
    spec = _spec(feature_contract_version=2)
    via_subprocess = evaluate_candidate_code(EXAMPLE_V2_CANDIDATE_CODE, bars, spec)
    via_bwrap = evaluate_candidate_code(
        EXAMPLE_V2_CANDIDATE_CODE,
        bars,
        spec,
        sandbox_mode="bwrap",
        hermes_venv=hermes_venv,
        hermes_clone=tmp_path,
        work=tmp_path / "work",
    )
    for sym, row in via_subprocess.items():
        for sig, val in row.items():
            got = via_bwrap.get(sym, {}).get(sig)
            assert val is None and got is None or got == pytest.approx(val)


def test_v2_example_candidate_evaluates_and_matches_legacy_momentum(bars):
    legacy = evaluate_candidate_code(GOOD_CODE, bars, _spec())
    v2 = evaluate_candidate_code(EXAMPLE_V2_CANDIDATE_CODE, bars, _spec(feature_contract_version=2))
    assert any(v is not None for row in v2.values() for v in row.values())
    checked = 0
    for sym, row in legacy.items():
        for sig, val in row.items():
            if val is not None:
                assert v2[sym][sig] == pytest.approx(val)
                checked += 1
    assert checked > 0


def test_legacy_campaign1_example_still_evaluates_under_default_v1(bars):
    scores = evaluate_candidate_code(EXAMPLE_CANDIDATE_CODE, bars, _spec())
    assert scores
    assert any(v is not None for row in scores.values() for v in row.values())


def test_v2_run_campaign_end_to_end(bars):
    gen = FakeHypothesisGenerator(
        [CandidateProposal("v2 21d momentum", EXAMPLE_V2_CANDIDATE_CODE, family="momentum")]
    )
    result = run_campaign(
        _spec(feature_contract_version=2),
        gen,
        bars,
        incumbent_metrics={"mean_ic": 0.0, "pooled_net_pct": 0.0, "fold_wins_vs_ew": 0, "n_folds": 7},
    )
    rec = result.records[0]
    assert rec.verdict in ("keep", "discard"), rec.reasons
    assert rec.metrics is not None and rec.metrics["mean_ic"] is not None


def test_volume_load_parity_vs_provider_day_bin(tmp_path):
    import struct as _struct

    provider = tmp_path / "qlib_provider"
    (provider / "calendars").mkdir(parents=True)
    (provider / "instruments").mkdir(parents=True)
    calendar = ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"]
    (provider / "calendars" / "day.txt").write_text("\n".join(calendar) + "\n")
    (provider / "instruments" / "all.txt").write_text("AAA\t2020-01-01\t2020-01-04\nBBB\t2020-01-01\t2020-01-04\n")
    expected = {}
    for sym, base_vol in (("aaa", 1000.0), ("bbb", 2000.0)):
        feat_dir = provider / "features" / sym
        feat_dir.mkdir(parents=True)
        series = {
            "open": [10.0, 11.0, 12.0, 13.0],
            "high": [10.5, 11.5, 12.5, 13.5],
            "low": [9.5, 10.5, 11.5, 12.5],
            "close": [10.2, 11.2, 12.2, 13.2],
            "volume": [base_vol + i * 100.0 for i in range(4)],
        }
        if sym == "aaa":
            expected = series
        for field, vals in series.items():
            raw = _struct.pack("<f", 0) + _struct.pack(f"<{len(vals)}f", *vals)
            (feat_dir / f"{field}.day.bin").write_bytes(raw)
    bars = BarsData.from_provider(tmp_path, window_end="2020-01-04")
    assert bars.volumes["AAA"] == {d: pytest.approx(v) for d, v in zip(calendar, expected["volume"], strict=True)}
    assert bars.highs["AAA"] == {d: pytest.approx(v) for d, v in zip(calendar, expected["high"], strict=True)}
    assert bars.lows["BBB"]["2020-01-03"] == pytest.approx(11.5)
    assert bars.closes["AAA"]["2020-01-02"] == pytest.approx(11.2)
    frame = build_feature_frame(bars)
    assert frame.volumes["AAA"][2] == pytest.approx(expected["volume"][2])
    assert frame.dollar_volume["AAA"][2] == pytest.approx(expected["volume"][2] * expected["close"][2])
