"""Bounded TradingAgents bull/bear trial via a loopback counting LiteLLM proxy.

Design: ``docs/plans/tradingagents-surface-probe-2026-12-11.md`` §Bounded-run.
Pin: TradingAgents Python ``v0.7.1`` @ ``c4544913a14ed3df5f1ed7b9e8483270ce20682a``
(installed into the isolated venv ``/tmp/ta-trial-venv`` from a ``git archive``
extract of the clone at that commit; the shared AdvisorAI venv is untouched,
its pandas pin conflicts with upstream's — see the probe).

Only the bare ``create_bull_researcher`` / ``create_bear_researcher`` nodes run
(no ``TradingAgentsGraph``, hence no analyst vendor fetches, no yfinance
identity lookup, no Memory-Log settlement invokes) on a hand-built
``AgentState`` carrying the identical synthetic PUBLIC council packet
(``frozen_packet()`` texts, verbatim) in the ``market_report`` slot — the
slot-mapping is disclosed in the evidence. ``max_debate_rounds=1``:
Bull then Bear, ``N = 2`` model calls exactly.

Hard stop: the host-side LiteLLM proxy (127.0.0.1 only, ONE free alias
``openrouter/meta/muse-ember-1.1:free``, ``num_retries: 0``) holds the real
key by name via ``CredentialResolver`` scope ``LITELLM`` (``secrets.env``
never sourced, value never printed). A host poller tails the proxy log
while the sandbox worker runs and kills the worker the moment more than
``N=2`` ``POST /v1/chat/completions`` access lines appear; the worker also
sets ``llm_max_retries=0`` so each node invoke is exactly one HTTP request.
The proxy is terminated in ``finally``.

Sandbox: bubblewrap ``--unshare-all --share-net`` mirroring the Hermes
smoke (loopback to the proxy works; network-egress denial is therefore NOT
attested — disclosed). The compensating controls are the tool-free bare
nodes (only reachable network code is the chat client to the configured
loopback base URL, behind the counting proxy) plus exact-env scrubbing:
the child carries only a synthetic dummy ``OPENAI_COMPATIBLE_API_KEY`` and
the worker reports env hashes so the host can assert the real key hash is
absent child-side.

Gate: ``ADVISORAI_RUN_NETWORK_TRADINGAGENTS=1`` required; absent, no proxy
or client is built. Output stops at the research artifact: no proposal,
no order authority, no trading state.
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
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

PROXY_ALIAS = "ta-trial-free"
UPSTREAM_MODEL = "openrouter/meta/muse-ember-1.1:free"
TA_PIN_COMMIT = "c4544913a14ed3df5f1ed7b9e8483270ce20682a"
TA_PIN_TAG = "v0.7.1"
MAX_CALLS = 2  # N = 2*D, D = max_debate_rounds = 1 (Bull 1 + Bear 1)
MAX_DEBATE_ROUNDS = 1
WALL_SECONDS = 300
SCHEMA = "advisorai.tradingagents-trial/v1"
RUN_DATE = "2026-12-11"

# Identical synthetic PUBLIC packet as the council smoke
# (``frozen_packet()`` in ``src/advisorai/agents/pydantic_council.py``),
# verbatim texts with source headers. Full packet -> market_report slot.
PACKET_SOURCES: tuple[tuple[str, str, str, str], ...] = (
    (
        "venue-tape",
        "venue_market_data",
        "approved-venue",
        "BTCUSDT last=65000 bid-ask spread nominal; tape complete for the window.",
    ),
    (
        "momentum-quant",
        "quant_signals",
        "quant-engine-v1",
        "20d momentum positive; realized volatility within its trailing band.",
    ),
    (
        "base-rate",
        "base_rates",
        "research-archive",
        "Historical breakout base rate after similar momentum is only 45%.",
    ),
    (
        "risk-budget",
        "risk_budget",
        "risk-engine-v1",
        "Open risk budget allows a small starter size; stop distance defined at 1.5%.",
    ),
)


def build_packet_text() -> str:
    """Render the frozen packet verbatim with source headers (slot-mapped)."""
    lines = [
        f"[{source_id}] (source_family={family}, origin={origin}) {text}"
        for source_id, family, origin, text in PACKET_SOURCES
    ]
    return "\n".join(lines)


def packet_sha256() -> str:
    return hashlib.sha256(build_packet_text().encode()).hexdigest()


def build_proxy_config() -> str:
    """LiteLLM config text: exactly one free upstream alias, env refs only."""
    return (
        "model_list:\n"
        f"  - model_name: {PROXY_ALIAS}\n"
        "    litellm_params:\n"
        f"      model: {UPSTREAM_MODEL}\n"
        "      api_key: os.environ/OPENROUTER_API_KEY\n"
        "      num_retries: 0\n"
        "general_settings:\n"
        "  master_key: os.environ/LITELLM_MASTER_KEY\n"
    )


def build_ta_config(base_url: str) -> dict[str, object]:
    """Trial config dict (both tiers pinned explicitly to the loopback proxy).

    Mirrored literally in the sandbox worker (``_WORKER_CODE``); the worker
    starts from upstream ``build_default_config()`` then applies exactly
    these overrides. ``max_tokens=4096``: council attempt-3 lesson — the
    muse reasoning model consumed a 1024 cap blank. ``llm_max_retries=0``:
    one HTTP request per node invoke, so the 2-call stop is exact.
    """
    return {
        "llm_provider": "openai_compatible",
        "quick_think_provider": "openai_compatible",
        "deep_think_provider": "openai_compatible",
        "quick_think_llm": PROXY_ALIAS,
        "deep_think_llm": PROXY_ALIAS,
        "backend_url": base_url,
        "quick_think_backend_url": base_url,
        "deep_think_backend_url": base_url,
        "llm_max_retries": 0,
        "max_tokens": 4096,
        "temperature": 0,
        "max_debate_rounds": MAX_DEBATE_ROUNDS,
        "checkpoint_enabled": False,
    }


def build_child_env(*, synthetic_key: str, proxy_base_url: str, ta_src: Path) -> dict[str, str]:
    """Exact child env: dummy key names only, no real credential names."""
    return {
        "HOME": "/sandbox/home",
        "TMPDIR": "/sandbox/tmp",
        "PATH": "/tmp/ta-trial-venv/bin:/usr/bin:/bin",
        "PYTHONPATH": str(ta_src),
        "PYTHONUNBUFFERED": "1",
        "OPENAI_COMPATIBLE_API_KEY": synthetic_key,
        "TRADINGAGENTS_NO_UPDATE_CHECK": "1",
        "TA_TRIAL_BASE_URL": proxy_base_url,
        "TA_TRIAL_ALIAS": PROXY_ALIAS,
    }


def build_bwrap_command(
    *,
    ta_venv: Path,
    ta_src: Path,
    sandbox_dir: Path,
    child_env: dict[str, str],
    inner_argv: list[str],
) -> list[str]:
    """bwrap argv mirroring the Hermes smoke posture (``--share-net``)."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise RuntimeError("host_sandbox_unavailable:bwrap_not_found")
    command: list[str] = [
        bwrap,
        "--unshare-all",
        "--share-net",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/ta-tmp",
    ]
    for root in (Path("/usr"), Path("/lib"), Path("/lib64"), Path("/etc")):
        if root.is_dir():
            command.extend(["--ro-bind", str(root), str(root)])
    command.extend(["--ro-bind", str(ta_venv), str(ta_venv)])
    command.extend(["--ro-bind", str(ta_src), str(ta_src)])
    command.extend(
        ["--bind", str(sandbox_dir), "/sandbox", "--chdir", "/sandbox", "--clearenv"]
    )
    for name, value in child_env.items():
        command.extend(["--setenv", name, value])
    command.extend(["--", *inner_argv])
    return command


def count_proxy_posts(log_text: str) -> int:
    """Count chat-completion access lines in the LiteLLM proxy log."""
    return len(re.findall(r'"POST /v1/chat/completions[^"]*"', log_text))


_WORKER_CODE = r'''
import hashlib, json, os, time, traceback

def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()

def main():
    result = {
        "env_hashes": {k: sha(v) for k, v in sorted(os.environ.items())},
        "turns": [],
        "status": "not_run",
        "failure": None,
    }
    try:
        import tradingagents
        from tradingagents.agents import create_bear_researcher, create_bull_researcher
        from tradingagents.default_config import build_default_config
        from tradingagents.llm_clients import create_tier_client

        result["tradingagents_version"] = getattr(tradingagents, "__version__", None)
        base_url = os.environ["TA_TRIAL_BASE_URL"]
        alias = os.environ["TA_TRIAL_ALIAS"]
        packet_text = open("/sandbox/packet.txt", encoding="utf-8").read()
        config = build_default_config()
        config.update({
            "llm_provider": "openai_compatible",
            "quick_think_provider": "openai_compatible",
            "deep_think_provider": "openai_compatible",
            "quick_think_llm": alias,
            "deep_think_llm": alias,
            "backend_url": base_url,
            "quick_think_backend_url": base_url,
            "deep_think_backend_url": base_url,
            "llm_max_retries": 0,
            "max_tokens": 4096,
            "temperature": 0,
            "max_debate_rounds": 1,
            "checkpoint_enabled": False,
            "results_dir": "/sandbox/results",
            "data_cache_dir": "/sandbox/cache",
            "memory_log_path": "/sandbox/memory.md",
        })
        # Remove any env-folded endpoint surprises: tiers already explicit.
        llm = create_tier_client(config, "quick").get_llm()

        class TimedLLM:
            """Wrap the real LLM: time each invoke, capture usage metadata."""
            def __init__(self, inner):
                self.inner = inner
                self.last = {}
            def invoke(self, prompt):
                t0 = time.monotonic()
                resp = self.inner.invoke(prompt)
                self.last = {
                    "latency_seconds": round(time.monotonic() - t0, 3),
                    "usage": getattr(resp, "usage_metadata", None),
                    "response_metadata": {
                        k: resp.response_metadata.get(k)
                        for k in ("model_name", "finish_reason")
                        if getattr(resp, "response_metadata", None)
                    },
                }
                return resp

        timed = TimedLLM(llm)
        bull = create_bull_researcher(timed)
        bear = create_bear_researcher(timed)
        packet_hash = sha(packet_text)
        state = {
            "messages": [("human", "BTCUSDT")],
            "company_of_interest": "BTCUSDT",
            "asset_type": "crypto",
            "instrument_context": (
                "BTCUSDT (synthetic PUBLIC council packet, run date 2026-12-11, "
                "packet sha256=" + packet_hash + ")"
            ),
            "trade_date": "2026-12-11",
            "past_context": "",
            "memory_note": "",
            "portfolio_context": "",
            "investment_debate_state": {
                "bull_history": "", "bear_history": "", "history": "",
                "current_response": "", "count": 0,
            },
            "risk_debate_state": {
                "aggressive_history": "", "conservative_history": "",
                "neutral_history": "", "history": "", "latest_speaker": "",
                "current_aggressive_response": "",
                "current_conservative_response": "",
                "current_neutral_response": "", "count": 0,
            },
            "market_report": packet_text,
            "fundamentals_report": "",
            "sentiment_report": "",
            "news_report": "",
        }
        for role, node in (("bull", bull), ("bear", bear)):
            out = node(state)
            state["investment_debate_state"] = out["investment_debate_state"]
            text = out["investment_debate_state"]["current_response"]
            result["turns"].append({
                "role": role,
                "text": text,
                "sha256": sha(text),
                "count_after": out["investment_debate_state"]["count"],
                **timed.last,
            })
        result["history"] = state["investment_debate_state"]["history"]
        result["final_count"] = state["investment_debate_state"]["count"]
        result["status"] = "completed"
    except Exception as exc:
        result["status"] = "failed"
        result["failure"] = type(exc).__name__ + ": " + str(exc)[:400]
        result["traceback_tail"] = traceback.format_exc()[-1200:]
    finally:
        with open("/sandbox/result.json", "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2, sort_keys=True, default=str)

main()
'''


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _resolve_openrouter_key(secrets_path: Path) -> tuple[str, str]:
    """Return (value, source_name) via CredentialResolver LITELLM scope only."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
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
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {api_key}"}, method="GET"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("proxy_response_not_object")
    return payload


def run_trial(
    *,
    secrets_path: Path,
    ta_venv: Path,
    ta_src: Path,
    litellm_venv: Path,
    evidence_out: Path | None,
) -> dict[str, object]:
    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "started_at": datetime.now(UTC).isoformat(),
        "status": "not_run",
        "run_date": RUN_DATE,
        "bounds": {
            "hard_stop_calls": MAX_CALLS,
            "max_debate_rounds": MAX_DEBATE_ROUNDS,
            "llm_max_retries": 0,
            "proxy_num_retries": 0,
            "wall_seconds": WALL_SECONDS,
            "max_tokens": 4096,
        },
        "ta_pin": {"tag": TA_PIN_TAG, "commit": TA_PIN_COMMIT},
        "proxy": {"upstream_model": UPSTREAM_MODEL, "alias": PROXY_ALIAS},
        "packet": {
            "sources": [
                {"source_id": s, "source_family": f, "origin": o, "text": t}
                for s, f, o, t in PACKET_SOURCES
            ],
            "text_sha256": packet_sha256(),
            "slot_mapping": (
                "full verbatim packet -> market_report; sentiment/news/"
                "fundamentals slots empty (upstream nodes render a "
                "'never produced' marker); asset_type=crypto"
            ),
        },
        "sandbox": {
            "choice": "bwrap --unshare-all --share-net (Hermes smoke posture)",
            "egress_denial_attested": False,
            "egress_caveat": (
                "loopback share means native egress is undenied; the bare "
                "bull/bear nodes bind no tools — the only reachable network "
                "code is the chat client to the loopback counting proxy"
            ),
        },
    }
    sandbox_dir: Path | None = None
    proxy_proc: subprocess.Popen[str] | None = None
    proxy_log_path: Path | None = None
    real_values: list[str] = []
    try:
        import tempfile

        real_key, key_source = _resolve_openrouter_key(secrets_path)
        real_values.append(real_key)
        evidence["credential_source_name"] = key_source  # name only, never value
        synthetic_key = "sk-ta-trial-" + secrets.token_urlsafe(24)
        real_values.append(synthetic_key)
        port = _find_free_port()
        base_url = f"http://127.0.0.1:{port}/v1"
        evidence["proxy"]["bind"] = "127.0.0.1"
        evidence["proxy"]["port"] = port
        evidence["ta_config"] = build_ta_config(base_url)

        work = Path(tempfile.mkdtemp(prefix="ta-trial-"))
        sandbox_dir = work / "sandbox"
        (sandbox_dir / "home").mkdir(parents=True)
        (sandbox_dir / "tmp").mkdir(parents=True)
        (sandbox_dir / "packet.txt").write_text(build_packet_text() + "\n", encoding="utf-8")
        (sandbox_dir / "worker.py").write_text(_WORKER_CODE, encoding="utf-8")
        proxy_cfg = work / "litellm-config.yaml"
        proxy_cfg.write_text(build_proxy_config(), encoding="utf-8")
        proxy_log_path = work / "proxy.log"

        proxy_env = {
            "OPENROUTER_API_KEY": real_key,
            "LITELLM_MASTER_KEY": synthetic_key,
            "HOME": str(work / "proxy-home"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONUNBUFFERED": "1",
        }
        (work / "proxy-home").mkdir(parents=True, exist_ok=True)
        with proxy_log_path.open("w", encoding="utf-8") as log_fh:
            proxy_proc = subprocess.Popen(
                [
                    str(litellm_venv / "bin" / "litellm"),
                    "--config",
                    str(proxy_cfg),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                env=proxy_env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
            )
            models_ok = False
            deadline = time.monotonic() + 90
            last_error = ""
            while time.monotonic() < deadline:
                if proxy_proc.poll() is not None:
                    last_error = f"proxy_exited:{proxy_proc.returncode}"
                    break
                try:
                    payload = _http_get_json(f"{base_url}/models", synthetic_key)
                    ids = [
                        str(item.get("id"))
                        for item in payload.get("data", [])  # type: ignore[union-attr]
                        if isinstance(item, dict)
                    ]
                    evidence["proxy"]["model_ids"] = ids
                    models_ok = ids == [PROXY_ALIAS]
                    last_error = "" if models_ok else f"proxy_models_mismatch:{ids}"
                    if models_ok:
                        break
                except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
                    last_error = type(exc).__name__
                time.sleep(1.0)
            if not models_ok:
                raise RuntimeError(f"proxy_not_ready:{last_error}")
            evidence["proxy"]["posts_before_worker"] = count_proxy_posts(
                proxy_log_path.read_text(encoding="utf-8", errors="ignore")
            )
            if evidence["proxy"]["posts_before_worker"] != 0:
                raise RuntimeError("proxy_post_count_nonzero_before_worker")

            child_env = build_child_env(
                synthetic_key=synthetic_key, proxy_base_url=base_url, ta_src=ta_src
            )
            inner_argv = [str(ta_venv / "bin" / "python"), "/sandbox/worker.py"]
            sandboxed = build_bwrap_command(
                ta_venv=ta_venv,
                ta_src=ta_src,
                sandbox_dir=sandbox_dir,
                child_env=child_env,
                inner_argv=inner_argv,
            )
            evidence["bwrap"] = {
                "net_unshared": "--share-net" not in sandboxed,
                "unshare_flags": [a for a in sandboxed if a.startswith("--unshare")],
                "share_net": "--share-net" in sandboxed,
                "cap_drop_all": "--cap-drop" in sandboxed,
                "clearenv": "--clearenv" in sandboxed,
            }

            # Counting hard stop: poll the proxy log; kill the worker the
            # moment a (N+1)-th chat-completion POST appears.
            hard_stop = {"triggered": False, "observed_posts": 0, "killed": False}
            started = time.monotonic()
            worker_proc = subprocess.Popen(
                sandboxed,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            stdout_tail = ""
            try:
                while True:
                    rc = worker_proc.poll()
                    if proxy_log_path.is_file():
                        posts = count_proxy_posts(
                            proxy_log_path.read_text(encoding="utf-8", errors="ignore")
                        )
                        hard_stop["observed_posts"] = posts
                        if posts > MAX_CALLS:
                            hard_stop["triggered"] = True
                            worker_proc.kill()
                            hard_stop["killed"] = True
                            break
                    if rc is not None:
                        break
                    if time.monotonic() - started > WALL_SECONDS:
                        worker_proc.kill()
                        hard_stop["triggered"] = True
                        hard_stop["timeout"] = True
                        break
                    time.sleep(0.2)
                try:
                    stdout_tail, _ = worker_proc.communicate(timeout=30)
                except subprocess.TimeoutExpired:
                    worker_proc.kill()
                    stdout_tail, _ = worker_proc.communicate(timeout=30)
            finally:
                if worker_proc.poll() is None:
                    worker_proc.kill()
                    worker_proc.wait(timeout=15)
            evidence["worker_elapsed_seconds"] = round(time.monotonic() - started, 3)
            evidence["worker_exit_code"] = worker_proc.returncode
            evidence["counting_hard_stop"] = hard_stop

            def _scrub(text: str) -> str:
                for secret_value in real_values:
                    text = text.replace(secret_value, "<redacted>")
                return text[-800:]

            evidence["worker_output_tail"] = _scrub(stdout_tail or "")

            result: dict[str, object] = {}
            result_path = sandbox_dir / "result.json"
            if result_path.is_file():
                result = json.loads(result_path.read_text(encoding="utf-8"))
            evidence["worker_status"] = result.get("status")
            evidence["worker_failure"] = result.get("failure")
            evidence["worker_traceback_tail"] = result.get("traceback_tail")
            evidence["tradingagents_version"] = result.get("tradingagents_version")
            evidence["turns"] = result.get("turns", [])
            evidence["final_count"] = result.get("final_count")
            evidence["history_sha256"] = (
                _sha256_text(str(result["history"])) if result.get("history") else None
            )

            env_hashes: dict[str, str] = result.get("env_hashes", {})  # type: ignore[assignment]
            expected_names = set(child_env) | {"LC_CTYPE", "PWD"}
            evidence["credential_isolation"] = {
                "real_key_hash_present_in_child": _sha256_text(real_key) in env_hashes.values(),
                "synthetic_key_hash_present_as_openai_compatible_key": (
                    env_hashes.get("OPENAI_COMPATIBLE_API_KEY") == _sha256_text(synthetic_key)
                ),
                "expected_env_names_only": set(env_hashes) == expected_names,
                "unexpected_env_names": sorted(set(env_hashes) - expected_names),
                "child_env_names": sorted(env_hashes),
            }
            evidence["proxy_completion_posts"] = count_proxy_posts(
                proxy_log_path.read_text(encoding="utf-8", errors="ignore")
            )
            evidence["within_call_bound"] = (
                isinstance(evidence["proxy_completion_posts"], int)
                and evidence["proxy_completion_posts"] <= MAX_CALLS
            )
            evidence["cost"] = {
                "upstream_model": UPSTREAM_MODEL,
                "status": (
                    "US$0.00 expected: single ':free' alias is the only "
                    "route in the proxy config; no paid alias present"
                ),
                "billed_usd": 0.0,
            }
            if hard_stop["triggered"]:
                raise RuntimeError(
                    f"counting_hard_stop_triggered:posts={hard_stop['observed_posts']}"
                )
            if result.get("status") != "completed":
                raise RuntimeError(
                    f"worker_not_completed:{result.get('failure') or 'no_result'}"
                )
            evidence["status"] = "completed"
    except Exception as exc:  # typed failure record; message carries no secrets
        evidence["status"] = "failed"
        evidence["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if proxy_proc is not None and proxy_proc.poll() is None:
            proxy_proc.terminate()
            try:
                proxy_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proxy_proc.kill()
                proxy_proc.wait(timeout=15)
        evidence["proxy_shutdown"] = True
        evidence_blob = json.dumps(evidence, sort_keys=True)
        leaked = any(v and v in evidence_blob for v in real_values)
        if proxy_log_path is not None and proxy_log_path.is_file():
            log_text = proxy_log_path.read_text(encoding="utf-8", errors="ignore")
            leaked = leaked or any(v and v in log_text for v in real_values)
            evidence.setdefault("proxy_completion_posts", count_proxy_posts(log_text))
        evidence.setdefault("credential_isolation", {})
        if isinstance(evidence["credential_isolation"], dict):
            evidence["credential_isolation"]["secret_values_absent_from_records"] = not leaked
        evidence["finished_at"] = datetime.now(UTC).isoformat()
        if evidence_out is not None:
            evidence_out.parent.mkdir(parents=True, exist_ok=True)
            evidence_out.write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        if sandbox_dir is not None:
            shutil.rmtree(sandbox_dir.parent, ignore_errors=True)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets-path", type=Path, default=Path("/mnt/c/projects/advisorai-v3/secrets.env")
    )
    parser.add_argument("--ta-venv", type=Path, default=Path("/tmp/ta-trial-venv"))
    parser.add_argument("--ta-src", type=Path, default=Path("/tmp/ta-trial-src"))
    parser.add_argument("--litellm-venv", type=Path, default=Path("/tmp/litellm-proxy-venv"))
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "docs/evidence/tradingagents-trial-2026-12-11.json",
    )
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_NETWORK_TRADINGAGENTS") != "1":
        print("refused: set ADVISORAI_RUN_NETWORK_TRADINGAGENTS=1 to run the TA trial")
        return 2
    for name, path in (
        ("ta_venv", args.ta_venv),
        ("ta_src", args.ta_src),
        ("litellm_venv", args.litellm_venv),
    ):
        if not path.is_dir():
            print(f"refused: {name} missing: {path}")
            return 2
    evidence = run_trial(
        secrets_path=args.secrets_path,
        ta_venv=args.ta_venv,
        ta_src=args.ta_src,
        litellm_venv=args.litellm_venv,
        evidence_out=args.evidence_out,
    )
    summary = {
        k: evidence.get(k)
        for k in (
            "status",
            "failure",
            "proxy_completion_posts",
            "within_call_bound",
            "worker_elapsed_seconds",
            "final_count",
        )
    }
    print(json.dumps(summary, sort_keys=True))
    return 0 if evidence.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
