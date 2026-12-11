"""Upstream Hermes real-model smoke runner: offline guards + live gate.

The offline tests pin the runner's safety contract (single free proxy alias,
dummy-only child env, shared-net bwrap labelling, hypothesis validation).
The live test is skip-guarded by ``ADVISORAI_RUN_HERMES_SMOKE=1`` and the
presence of the disposable venvs/clone; it never runs in the default suite.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "hermes_real_model_smoke", _REPO / "scripts" / "run_hermes_real_model_smoke.py"
)
assert _spec is not None and _spec.loader is not None
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)

_VALID = {
    "schema": "hypothesis-card-like/v1",
    "source_id": smoke.PACKET_SOURCE_ID,
    "claim": "c",
    "economic_rationale": "r",
    "universe": "u",
    "horizon": "h",
    "baseline": "b",
    "preregistered_plan": "p",
    "failure_modes": ["f"],
}


def test_proxy_config_has_single_free_alias_and_env_refs_only():
    cfg = smoke.build_proxy_config()
    assert cfg.count("model_name:") == 1
    assert smoke.UPSTREAM_MODEL in cfg
    assert smoke.FREE_MODEL_ID in cfg
    assert "os.environ/OPENROUTER_API_KEY" in cfg
    assert "os.environ/LITELLM_MASTER_KEY" in cfg
    assert "sk-" not in cfg  # no literal key material in config text


def test_hermes_config_caps_and_template_key_only():
    cfg = smoke.build_hermes_config("http://127.0.0.1:9/v1")
    assert 'api_key: "${OPENAI_API_KEY}"' in cfg
    assert f"max_turns: {smoke.MAX_TURNS}" in cfg
    assert "api_max_retries: 0" in cfg
    assert "127.0.0.1:9" in cfg


def test_child_env_carries_dummy_key_names_only():
    env = smoke.build_child_env(synthetic_key="sk-fake", proxy_base_url="http://127.0.0.1:9/v1")
    assert set(env) == {
        "HOME",
        "HERMES_HOME",
        "TMPDIR",
        "PATH",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "HERMES_MAX_ITERATIONS",
    }
    assert "OPENROUTER_API_KEY" not in env
    assert "ADVISORAI_LLM_API_KEY" not in env


def test_bwrap_command_shares_net_explicitly_and_drops_caps(tmp_path):
    env = smoke.build_child_env(synthetic_key="sk-fake", proxy_base_url="http://127.0.0.1:9/v1")
    cmd = smoke.build_bwrap_command(
        hermes_venv=Path("/tmp/hermes-smoke-venv"),
        hermes_clone=Path("/tmp/hermes-agent"),
        sandbox_dir=tmp_path,
        child_env=env,
        inner_argv=["hermes"],
        network_mode="share-net",
    )
    assert "--share-net" in cmd  # loopback to proxy: net denial NOT attested
    assert "--unshare-net" not in cmd
    assert "--unshare-all" in cmd
    assert cmd[cmd.index("--cap-drop") + 1] == "ALL"
    assert "--clearenv" in cmd
    setenv_names = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--setenv"]
    assert set(setenv_names) == set(env)


def test_prompt_embeds_packet_and_artifact_path():
    prompt = smoke.build_prompt(smoke.PACKET)
    assert smoke.PACKET_SOURCE_ID in prompt
    assert "/sandbox/hypothesis.json" in prompt


def test_validate_hypothesis_accepts_valid_and_rejects_bad():
    assert smoke.validate_hypothesis(json.dumps(_VALID), smoke.PACKET)["claim"] == "c"
    wrong = {**_VALID, "source_id": "other"}
    with pytest.raises(ValueError, match="source_id"):
        smoke.validate_hypothesis(json.dumps(wrong), smoke.PACKET)
    missing = {k: v for k, v in _VALID.items() if k != "claim"}
    with pytest.raises(ValueError, match="claim"):
        smoke.validate_hypothesis(json.dumps(missing), smoke.PACKET)
    with pytest.raises(ValueError, match="not_json"):
        smoke.validate_hypothesis("not json", smoke.PACKET)


_LIVE_READY = (
    os.environ.get("ADVISORAI_RUN_HERMES_SMOKE") == "1"
    and Path("/tmp/hermes-smoke-venv/bin/hermes").is_file()
    and Path("/tmp/litellm-proxy-venv/bin/litellm").is_file()
    and (Path.home() / "advisorai-external/hermes-agent").is_dir()
)


@pytest.mark.skipif(not _LIVE_READY, reason="live Hermes smoke not enabled/provisioned")
def test_live_hermes_real_model_smoke(tmp_path):
    evidence = smoke.run_smoke(
        secrets_path=Path("/mnt/c/projects/advisorai-v3/secrets.env"),
        hermes_venv=Path("/tmp/hermes-smoke-venv"),
        litellm_venv=Path("/tmp/litellm-proxy-venv"),
        hermes_clone=Path.home() / "advisorai-external/hermes-agent",
        evidence_out=tmp_path / "evidence.json",
    )
    assert evidence["status"] == "completed"
    assert evidence["within_call_bound"] is True
    assert evidence["credential_isolation"]["real_key_hash_present_in_child"] is False
    assert evidence["credential_isolation"]["secret_values_absent_from_records"] is True
    assert len(str(evidence["artifact_sha256"])) == 64
