"""RD-Agent bounded trial: embed-server + launcher wiring (no real calls).

Offline-only: a fake Embedder provider exercises the OpenAI-compatible
endpoint and its dummy-key gate; launcher builders are asserted to carry
env-ref-only proxy config, dummy child keys, and the <=30-call bound.
No credential, network, or upstream model is involved.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pytest.importorskip("fastapi", reason="fastapi not installed (project venv only)")
embed_server = _load("rd_trial_embed_server", "scripts/run_local_embedding_server.py")
launcher = _load("rd_trial_launcher", "scripts/run_rdagent_trial.py")

class _FakeProvider:
    dimension = 3
    version = "fake:test"

    def embed_many(self, texts):
        return tuple(
            (float(len(t) % 5), 1.0, 0.0) for t in texts
        )


@pytest.fixture()
def client():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    app = embed_server.create_app(provider=_FakeProvider())
    return TestClient(app)


def test_healthz_reports_fake_provider(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["dimension"] == 3


def test_embeddings_requires_nonempty_dummy_key(client):
    assert client.post("/v1/embeddings", json={"input": "x"}).status_code == 401
    assert (
        client.post(
            "/v1/embeddings",
            json={"input": "x"},
            headers={"Authorization": "Bearer "},
        ).status_code
        == 401
    )


def test_embeddings_shape_and_values(client):
    resp = client.post(
        "/v1/embeddings",
        json={"model": "bge-small-en-v1.5", "input": ["ab", "abcd"]},
        headers={"Authorization": "Bearer dummy-local-key"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert [d["index"] for d in data] == [0, 1]
    assert data[0]["embedding"] == [2.0, 1.0, 0.0]
    assert data[1]["embedding"] == [4.0, 1.0, 0.0]
    assert all(math.isfinite(v) for d in data for v in d["embedding"])
    assert client.get("/healthz").json()["requests"] == 1


def test_embeddings_rejects_bad_input(client):
    resp = client.post(
        "/v1/embeddings",
        json={"input": []},
        headers={"Authorization": "Bearer dummy"},
    )
    assert resp.status_code == 400


def test_proxy_config_has_only_env_refs_and_two_aliases():
    cfg = launcher.build_proxy_config("http://127.0.0.1:1234/v1")
    assert launcher.CHAT_ALIAS in cfg
    assert launcher.EMBED_ALIAS in cfg
    assert launcher.UPSTREAM_MODEL in cfg
    assert "os.environ/OPENROUTER_API_KEY" in cfg
    assert "sk-" not in cfg  # no literal secret material


def test_child_env_dummy_key_and_bounds(tmp_path):
    py = tmp_path / "venv" / "bin" / "python"
    env = launcher.build_child_env(
        proxy_base_url="http://127.0.0.1:9/v1",
        dummy_key="dummy-value",
        work_dir=tmp_path,
        trial_python=py,
    )
    assert env["OPENAI_API_KEY"] == "dummy-value"
    assert "OPENROUTER" not in " ".join(env)  # real credential name never reaches child
    assert env["LITELLM_MAX_RETRY"] == "1"
    assert env["MAX_RETRY"] == "1"  # feeds LLM_SETTINGS (base.py retry loop)
    assert env["LITELLM_CHAT_MODEL"] == f"openai/{launcher.CHAT_ALIAS}"
    assert env["LITELLM_EMBEDDING_MODEL"] == f"openai/{launcher.EMBED_ALIAS}"


def test_call_bounds_are_the_preregistered_ones():
    assert launcher.MAX_PROPOSALS == 5
    assert launcher.MAX_UPSTREAM_CALLS == 30
    assert launcher.WALL_SECONDS == 1200


def test_count_proxy_calls():
    log = (
        '127.0.0.1 - "POST /v1/chat/completions HTTP/1.1" 200 OK\n'
        '127.0.0.1 - "POST /v1/embeddings HTTP/1.1" 200 OK\n'
        '127.0.0.1 - "GET /v1/models HTTP/1.1" 200 OK\n'
        '127.0.0.1 - "POST /v1/chat/completions HTTP/1.1" 200 OK\n'
    )
    assert launcher.count_proxy_calls(log) == {"chat_posts": 2, "embedding_posts": 1}
