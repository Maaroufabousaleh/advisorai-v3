"""TradingAgents bull/bear bounded trial runner: offline guards + live gate.

Offline tests pin the safety contract from the probe design (single free
proxy alias, both LLM tiers pinned to loopback, retries 0, 2-call hard
stop, dummy-only child env, shared-net bwrap labelling, verbatim packet).
The live test is skip-guarded by ``ADVISORAI_RUN_NETWORK_TRADINGAGENTS=1``
and the disposable venvs; it never runs in the default suite.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "ta_trial", _REPO / "scripts" / "run_tradingagents_trial.py"
)
assert _spec is not None and _spec.loader is not None
trial = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trial)


def test_packet_texts_verbatim_and_hash_pinned():
    # Identical texts to the council frozen_packet() (probe §Packet).
    texts = [t for _s, _f, _o, t in trial.PACKET_SOURCES]
    assert texts == [
        "BTCUSDT last=65000 bid-ask spread nominal; tape complete for the window.",
        "20d momentum positive; realized volatility within its trailing band.",
        "Historical breakout base rate after similar momentum is only 45%.",
        "Open risk budget allows a small starter size; stop distance defined at 1.5%.",
    ]
    assert trial.packet_sha256() == (
        "f3198144f8b9d0d59a6f108e3af80f6f8aff1f3d8161548fe788b544bd757fa2"
    )


def test_proxy_config_single_free_alias_no_retries_env_refs_only():
    cfg = trial.build_proxy_config()
    assert cfg.count("model_name:") == 1
    assert trial.UPSTREAM_MODEL in cfg
    assert "num_retries: 0" in cfg
    assert "os.environ/OPENROUTER_API_KEY" in cfg
    assert "sk-" not in cfg  # no literal key material in config text


def test_ta_config_pins_both_tiers_to_loopback_with_zero_retries():
    cfg = trial.build_ta_config("http://127.0.0.1:9/v1")
    assert cfg["llm_provider"] == "openai_compatible"
    assert cfg["quick_think_provider"] == "openai_compatible"
    assert cfg["deep_think_provider"] == "openai_compatible"
    assert cfg["quick_think_llm"] == trial.PROXY_ALIAS
    assert cfg["deep_think_llm"] == trial.PROXY_ALIAS
    for key in ("backend_url", "quick_think_backend_url", "deep_think_backend_url"):
        assert cfg[key] == "http://127.0.0.1:9/v1"
    assert cfg["llm_max_retries"] == 0
    assert cfg["max_debate_rounds"] == 1
    assert cfg["max_tokens"] == 4096


def test_child_env_carries_dummy_key_names_only():
    env = trial.build_child_env(
        synthetic_key="sk-fake",
        proxy_base_url="http://127.0.0.1:9/v1",
        ta_src=Path("/tmp/ta-trial-src"),
    )
    assert env["OPENAI_COMPATIBLE_API_KEY"] == "sk-fake"
    assert "OPENROUTER_API_KEY" not in env
    assert "ADVISORAI_LLM_API_KEY" not in env
    assert env["TRADINGAGENTS_NO_UPDATE_CHECK"] == "1"


def test_count_proxy_posts_counts_only_chat_completions():
    log = (
        '127.0.0.1 - "GET /v1/models HTTP/1.1" 200\n'
        '127.0.0.1 - "POST /v1/chat/completions HTTP/1.1" 200\n'
        '127.0.0.1 - "POST /v1/chat/completions HTTP/1.1" 429\n'
    )
    assert trial.count_proxy_posts(log) == 2
    assert trial.count_proxy_posts("") == 0


def test_worker_code_is_bare_nodes_only_no_full_graph():
    code = trial._WORKER_CODE
    assert "create_bull_researcher" in code
    assert "create_bear_researcher" in code
    assert "TradingAgentsGraph" not in code
    assert '"llm_max_retries": 0' in code
    assert '"max_debate_rounds": 1' in code


def test_bwrap_command_shares_net_explicitly_and_drops_caps(tmp_path):
    if not Path("/usr/bin/bwrap").exists():
        pytest.skip("bwrap not available")
    env = trial.build_child_env(
        synthetic_key="sk-fake",
        proxy_base_url="http://127.0.0.1:9/v1",
        ta_src=Path("/tmp/ta-trial-src"),
    )
    cmd = trial.build_bwrap_command(
        ta_venv=Path("/tmp/ta-trial-venv"),
        ta_src=Path("/tmp/ta-trial-src"),
        sandbox_dir=tmp_path,
        child_env=env,
        inner_argv=[str(Path("/tmp/ta-trial-venv/bin/python")), "/sandbox/worker.py"],
    )
    assert "--share-net" in cmd
    assert "--clearenv" in cmd
    assert "--cap-drop" in cmd
    setenv_names = {cmd[i + 1] for i, a in enumerate(cmd) if a == "--setenv"}
    assert setenv_names == set(env)


_LIVE_READY = (
    os.environ.get("ADVISORAI_RUN_NETWORK_TRADINGAGENTS") == "1"
    and Path("/tmp/ta-trial-venv/bin/python").is_file()
    and Path("/tmp/ta-trial-src/tradingagents").is_dir()
    and Path("/tmp/litellm-proxy-venv/bin/litellm").is_file()
)


@pytest.mark.skipif(not _LIVE_READY, reason="live TA trial not enabled/provisioned")
def test_live_tradingagents_bull_bear_trial(tmp_path):
    evidence = trial.run_trial(
        secrets_path=Path("/mnt/c/projects/advisorai-v3/secrets.env"),
        ta_venv=Path("/tmp/ta-trial-venv"),
        ta_src=Path("/tmp/ta-trial-src"),
        litellm_venv=Path("/tmp/litellm-proxy-venv"),
        evidence_out=tmp_path / "evidence.json",
    )
    assert evidence["status"] == "completed"
    assert evidence["proxy_completion_posts"] == trial.MAX_CALLS == 2
    assert evidence["within_call_bound"] is True
    assert evidence["counting_hard_stop"]["triggered"] is False
    assert evidence["credential_isolation"]["real_key_hash_present_in_child"] is False
    assert evidence["credential_isolation"]["secret_values_absent_from_records"] is True
    assert [t["role"] for t in evidence["turns"]] == ["bull", "bear"]
    assert evidence["final_count"] == 2
    assert evidence["cost"]["billed_usd"] == 0.0
