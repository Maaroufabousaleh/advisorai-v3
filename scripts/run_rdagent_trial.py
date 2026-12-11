"""Bounded credentialed RD-Agent trial launcher (<=5 proposals, $0).

Pattern follows scripts/run_hermes_real_model_smoke.py: resolve the
OpenRouter key by name through CredentialResolver LITELLM scope only,
inject it ONLY into the loopback LiteLLM proxy process env, give the
RD-Agent child dummy keys pointing at the proxy, count proxy-side chat
POSTs and hard-kill the child at the call/wall bounds, and scrub any
secret value out of recorded artifacts.

Topology (all loopback):
  RD-Agent child (rdagent==1.0.0 venv)
    LITELLM_CHAT_MODEL=openai/rd-trial-chat
    -> LiteLLM proxy (alias rd-trial-chat -> openrouter/meta/muse-ember-1.1:free)
    LITELLM_EMBEDDING_MODEL=openai/rd-trial-embed
    -> LiteLLM proxy (alias rd-trial-embed -> openai/bge-small-en-v1.5
       at the local embedding server)
  Local embedding server (project venv, scripts/run_local_embedding_server.py)
    POST /v1/embeddings over LocalEmbeddingProvider (cached BGE-small)

Bounds: <=5 proposals (child-sliced, recorded), <=30 upstream chat calls
(proxy-log counted, child killed past the bound), 20-min wall for the
child, LITELLM_MAX_RETRY=1; rdagent-internal retry loops above that layer
are recorded honestly in the evidence doc, not hidden.

Run (refuses without ADVISORAI_RUN_RD_TRIAL=1):
  uv venv --python 3.11 /tmp/rdagent-trial-venv
  uv pip install --python /tmp/rdagent-trial-venv/bin/python rdagent==1.0.0 pandas==2.2.3
  ADVISORAI_RUN_RD_TRIAL=1 .venv/bin/python scripts/run_rdagent_trial.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

CHAT_ALIAS = "rd-trial-chat"
EMBED_ALIAS = "rd-trial-embed"
EMBED_MODEL_NAME = "bge-small-en-v1.5"
UPSTREAM_MODEL = "openrouter/meta/muse-ember-1.1:free"
FREE_MODEL_ID = "meta/muse-ember-1.1:free"
MAX_PROPOSALS = 5
MAX_UPSTREAM_CALLS = 30
WALL_SECONDS = 1200
POLL_SECONDS = 0.5
SCHEMA = "advisorai.rdagent-trial/v1"
REPO = Path(__file__).resolve().parents[1]


def build_proxy_config(embed_base_url: str) -> str:
    """LiteLLM config: one free chat alias + one local embedding alias."""
    return (
        "model_list:\n"
        f"  - model_name: {CHAT_ALIAS}\n"
        "    litellm_params:\n"
        f"      model: {UPSTREAM_MODEL}\n"
        "      api_key: os.environ/OPENROUTER_API_KEY\n"
        f"  - model_name: {EMBED_ALIAS}\n"
        "    litellm_params:\n"
        f"      model: openai/{EMBED_MODEL_NAME}\n"
        f"      api_base: {embed_base_url}\n"
        "      api_key: os.environ/RD_EMBED_DUMMY_KEY\n"
        "general_settings:\n"
        "  master_key: os.environ/LITELLM_MASTER_KEY\n"
    )


def build_child_env(
    *, proxy_base_url: str, dummy_key: str, work_dir: Path, trial_python: Path
) -> dict[str, str]:
    """Exact RD-child env: dummy key names only, retry/window bounds set."""
    return {
        "PATH": f"{trial_python.parent}:/usr/bin:/bin",
        "HOME": str(work_dir / "child-home"),
        "TMPDIR": str(work_dir / "tmp"),
        "PYTHONUNBUFFERED": "1",
        "OPENAI_API_BASE": proxy_base_url,
        "OPENAI_API_KEY": dummy_key,
        "LITELLM_CHAT_MODEL": f"openai/{CHAT_ALIAS}",
        "LITELLM_EMBEDDING_MODEL": f"openai/{EMBED_ALIAS}",
        "LITELLM_MAX_RETRY": "1",
        "LITELLM_CHAT_STREAM": "false",
        "LITELLM_ENABLE_RESPONSE_SCHEMA": "false",
        "LITELLM_LOG_LLM_CHAT_CONTENT": "false",
        # Unprefixed names feed LLMSettings (the retry loop in
        # rdagent/oai/backend/base.py reads LLM_SETTINGS.max_retry);
        # prefixed names feed the LiteLLMSettings subclass. Set both.
        "MAX_RETRY": "1",
        "CHAT_STREAM": "false",
        "FACTOR_CoSTEER_MAX_LOOP": "1",
        "FACTOR_CoSTEER_PYTHON_BIN": str(trial_python),
        "FACTOR_CoSTEER_FILE_BASED_EXECUTION_TIMEOUT": "120",
    }


def count_proxy_calls(log_text: str) -> dict[str, int]:
    """Proxy-side call accounting from access-log POST lines."""
    return {
        "chat_posts": len(
            re.findall(r"POST /v1/chat/completions|POST /chat/completions", log_text)
        ),
        "embedding_posts": len(re.findall(r"POST /v1/embeddings|POST /embeddings", log_text)),
    }


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _resolve_openrouter_key(secrets_path: Path) -> tuple[str, str]:
    """Return (value, source_name) via CredentialResolver LITELLM scope only."""
    sys.path.insert(0, str(REPO / "src"))
    from advisorai.config import CredentialAlias, CredentialResolver, CredentialScope

    resolver = CredentialResolver.from_env_file(secrets_path)
    scoped = resolver.resolve(CredentialScope.LITELLM)
    if scoped.get("OPENROUTER_API_KEY", "").strip():
        return scoped["OPENROUTER_API_KEY"], "OPENROUTER_API_KEY"
    aliased = resolver.resolve(
        CredentialScope.LITELLM,
        aliases=[CredentialAlias(target="OPENROUTER_API_KEY", source="ADVISORAI_LLM_API_KEY")],
    )
    if aliased.get("OPENROUTER_API_KEY", "").strip():
        return aliased["OPENROUTER_API_KEY"], "ADVISORAI_LLM_API_KEY(via alias)"
    raise RuntimeError("credential_missing:OPENROUTER_API_KEY not in LITELLM scope")


def _http_get_json(url: str, api_key: str, timeout: float = 10.0) -> dict[str, object]:
    import urllib.request

    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {api_key}"}, method="GET"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("response_not_object")
    return payload


def _terminate(proc: subprocess.Popen[str] | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=15)


def run_trial(
    *,
    secrets_path: Path,
    trial_venv: Path,
    project_python: Path,
    evidence_out: Path | None,
    proxy_venv: Path | None = None,
    keep_sandbox: bool = False,
) -> dict[str, object]:
    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "started_at": datetime.now(UTC).isoformat(),
        "status": "not_run",
        "bounds": {
            "max_proposals": MAX_PROPOSALS,
            "max_upstream_calls": MAX_UPSTREAM_CALLS,
            "wall_seconds": WALL_SECONDS,
            "litellm_max_retry": 1,
            "docker_qrun": False,
        },
        "proxy": {
            "upstream_model": UPSTREAM_MODEL,
            "chat_alias": CHAT_ALIAS,
            "embed_alias": EMBED_ALIAS,
        },
        "rdagent_version_pin": "rdagent==1.0.0 pandas==2.2.3 (isolated /tmp/rdagent-trial-venv)",
    }
    work: Path | None = None
    procs: dict[str, subprocess.Popen[str]] = {}
    real_values: list[str] = []
    embed_log_path: Path | None = None
    proxy_log_path: Path | None = None
    child_result: dict[str, object] = {}
    try:
        real_key, key_source = _resolve_openrouter_key(secrets_path)
        real_values.append(real_key)
        evidence["credential_source_name"] = key_source
        master_key = "sk-rd-trial-" + secrets.token_urlsafe(24)
        embed_dummy = "sk-rd-trial-embed-" + secrets.token_urlsafe(24)
        real_values.extend([master_key, embed_dummy])

        work = Path(tempfile.mkdtemp(prefix="rdagent-trial-"))
        (work / "child-home").mkdir(parents=True)
        (work / "tmp").mkdir(parents=True)
        embed_port = _find_free_port()
        proxy_port = _find_free_port()
        embed_base = f"http://127.0.0.1:{embed_port}/v1"
        proxy_base = f"http://127.0.0.1:{proxy_port}/v1"
        evidence["embed_server"] = {
            "bind": "127.0.0.1",
            "port": embed_port,
            "model": EMBED_MODEL_NAME,
        }
        evidence["proxy"].update({"bind": "127.0.0.1", "port": proxy_port})

        # 1) Local embedding server (project venv: fastapi/uvicorn/torch).
        embed_log_path = work / "embed-server.log"
        with embed_log_path.open("w", encoding="utf-8") as log_fh:
            procs["embed"] = subprocess.Popen(
                [
                    str(project_python),
                    str(REPO / "scripts" / "run_local_embedding_server.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(embed_port),
                ],
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
            )
        embed_ready = False
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if procs["embed"].poll() is not None:
                break
            try:
                health = _http_get_json(
                    f"http://127.0.0.1:{embed_port}/healthz", embed_dummy, timeout=5
                )
                embed_ready = health.get("status") == "ok"
                if embed_ready:
                    evidence["embed_server"]["dimension"] = health.get("dimension")
                    evidence["embed_server"]["version"] = health.get("version")
                    break
            except Exception:  # noqa: BLE001 - readiness probe, typed below
                pass
            time.sleep(1.0)
        if not embed_ready:
            raise RuntimeError("embed_server_not_ready")

        # 2) LiteLLM proxy (trial venv binary) fronting chat + embedding.
        proxy_cfg = work / "litellm-config.yaml"
        proxy_cfg.write_text(build_proxy_config(embed_base), encoding="utf-8")
        proxy_log_path = work / "proxy.log"
        (work / "proxy-home").mkdir(parents=True, exist_ok=True)
        proxy_env = {
            "OPENROUTER_API_KEY": real_key,
            "RD_EMBED_DUMMY_KEY": embed_dummy,
            "LITELLM_MASTER_KEY": master_key,
            "HOME": str(work / "proxy-home"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONUNBUFFERED": "1",
        }
        with proxy_log_path.open("w", encoding="utf-8") as log_fh:
            procs["proxy"] = subprocess.Popen(
                [
                    str((proxy_venv or trial_venv) / "bin" / "litellm"),
                    "--config",
                    str(proxy_cfg),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(proxy_port),
                ],
                env=proxy_env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
            )
        models_ok = False
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if procs["proxy"].poll() is not None:
                break
            try:
                payload = _http_get_json(f"{proxy_base}/models", master_key)
                ids = [str(i.get("id")) for i in payload.get("data", []) if isinstance(i, dict)]  # type: ignore[union-attr]
                evidence["proxy"]["model_ids"] = ids
                models_ok = ids == [CHAT_ALIAS, EMBED_ALIAS]
                if models_ok:
                    break
            except Exception:  # noqa: BLE001 - readiness probe
                pass
            time.sleep(1.0)
        if not models_ok:
            raise RuntimeError("proxy_not_ready")

        # 3) RD-Agent child with hard call/wall bounds (poll proxy log).
        child_env = build_child_env(
            proxy_base_url=proxy_base,
            dummy_key=master_key,
            work_dir=work,
            trial_python=trial_venv / "bin" / "python",
        )
        evidence["child_env_names"] = sorted(child_env)
        result_path = work / "child-result.json"
        child_log_path = work / "rd-child.log"
        started = time.monotonic()
        kill_reason: str | None = None
        with child_log_path.open("w", encoding="utf-8") as log_fh:
            procs["child"] = subprocess.Popen(
                [
                    str(trial_venv / "bin" / "python"),
                    str(REPO / "scripts" / "run_rdagent_trial_child.py"),
                    str(result_path),
                    str(work),
                ],
                cwd=str(work),
                env=child_env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
            )
            while True:
                rc = procs["child"].poll()
                elapsed = time.monotonic() - started
                counts = (
                    count_proxy_calls(proxy_log_path.read_text(encoding="utf-8", errors="ignore"))
                    if proxy_log_path.is_file()
                    else {"chat_posts": 0, "embedding_posts": 0}
                )
                if counts["chat_posts"] > MAX_UPSTREAM_CALLS:
                    kill_reason = f"upstream_call_bound_exceeded:{counts['chat_posts']}"
                    _terminate(procs["child"])
                    break
                if elapsed > WALL_SECONDS:
                    kill_reason = "wall_bound_exceeded"
                    _terminate(procs["child"])
                    break
                if rc is not None:
                    break
                time.sleep(POLL_SECONDS)
        evidence["child_elapsed_seconds"] = round(time.monotonic() - started, 3)
        evidence["child_exit_code"] = procs["child"].returncode
        evidence["kill_reason"] = kill_reason
        if result_path.is_file():
            child_result = json.loads(result_path.read_text(encoding="utf-8"))
        evidence["child_status"] = child_result.get("status")
        evidence["child_result"] = child_result
        if kill_reason is not None:
            raise RuntimeError(kill_reason)
        if child_result.get("status") != "completed":
            raise RuntimeError(
                f"child_failed:{child_result.get('failure_traceback_tail', '')[-300:]}"
            )
        evidence["status"] = "completed"
    except Exception as exc:  # noqa: BLE001 - typed failure record, no secrets in message
        evidence["status"] = "failed"
        evidence["failure"] = f"{type(exc).__name__}: {exc}"[:500]
        if child_result:
            evidence.setdefault("child_result", child_result)
    finally:
        for name in ("child", "proxy", "embed"):
            _terminate(procs.get(name))
        evidence["servers_shutdown"] = True
        if proxy_log_path is not None and proxy_log_path.is_file():
            evidence["proxy_calls"] = count_proxy_calls(
                proxy_log_path.read_text(encoding="utf-8", errors="ignore")
            )
        if embed_log_path is not None and embed_log_path.is_file():
            evidence["embed_server_requests"] = embed_log_path.read_text(
                encoding="utf-8", errors="ignore"
            ).count("EMBEDDINGS_REQUEST")
        result = child_result if child_result else evidence.get("child_result", {})
        if isinstance(result, dict):
            evidence["upstream_calls"] = evidence.get("proxy_calls", {}).get("chat_posts")  # type: ignore[union-attr]
            evidence["within_call_bound"] = (
                isinstance(evidence.get("upstream_calls"), int)
                and evidence["upstream_calls"] <= MAX_UPSTREAM_CALLS
            )
        evidence_blob = json.dumps(evidence, sort_keys=True)
        leaked = any(v and v in evidence_blob for v in real_values)
        evidence["secret_values_absent_from_evidence"] = not leaked
        evidence["finished_at"] = datetime.now(UTC).isoformat()
        if evidence_out is not None:
            evidence_out.parent.mkdir(parents=True, exist_ok=True)
            evidence_out.write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        if work is not None and not keep_sandbox:
            keep = work / "kept"
            if keep.is_dir():
                shutil.rmtree(work, ignore_errors=True)
            else:
                shutil.rmtree(work, ignore_errors=True)
        if work is not None and keep_sandbox:
            evidence["sandbox_kept_at"] = str(work)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets-path", type=Path, default=Path("/mnt/c/projects/advisorai-v3/secrets.env")
    )
    parser.add_argument("--trial-venv", type=Path, default=Path("/tmp/rdagent-trial-venv"))
    parser.add_argument("--proxy-venv", type=Path, default=Path("/tmp/litellm-proxy-venv"))
    parser.add_argument(
        "--project-python",
        type=Path,
        default=REPO.parent / "advisorai-v3" / ".venv" / "bin" / "python",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=REPO / "docs" / "runbooks" / "rdagent-trial-2026-12-11.json",
    )
    parser.add_argument("--keep-sandbox", action="store_true")
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_RD_TRIAL") != "1":
        print("refused: set ADVISORAI_RUN_RD_TRIAL=1 to run the credentialed RD-Agent trial")
        return 2
    if not (args.trial_venv / "bin" / "python").is_file():
        print(f"refused: trial venv missing: {args.trial_venv}")
        return 2
    if not args.project_python.is_file():
        # Fallback: sibling worktree main checkout venv, else sys.executable.
        alt = Path("/mnt/c/projects/advisorai-v3/.venv/bin/python")
        args.project_python = alt if alt.is_file() else Path(sys.executable)
    evidence = run_trial(
        secrets_path=args.secrets_path,
        trial_venv=args.trial_venv,
        project_python=args.project_python,
        proxy_venv=args.proxy_venv if (args.proxy_venv / "bin" / "litellm").is_file() else None,
        evidence_out=args.evidence_out,
        keep_sandbox=args.keep_sandbox,
    )
    summary = {
        k: evidence.get(k)
        for k in (
            "status",
            "failure",
            "upstream_calls",
            "within_call_bound",
            "child_elapsed_seconds",
            "proxy_calls",
            "embed_server_requests",
        )
    }
    print(json.dumps(summary, sort_keys=True))
    return 0 if evidence.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
