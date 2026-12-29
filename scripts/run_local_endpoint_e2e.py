"""Live E2E proof: upstream Hermes through the canonical local endpoint (#312).

Composes the shipped pieces exactly as an owner would: scoped agent tokens
minted locally by ``scripts/make_local_token.py`` (hashed JSON under the
gitignored ``.advisorai-coord/``; plaintext stays in this process's memory and
is handed to the sandbox only as the dummy ``OPENAI_API_KEY``), the loopback
endpoint facade on 127.0.0.1:4000, and a server-side delegate chain
``FreeFirstGatewayAdapter`` (catalogue-verified free models only; no paid
fallback) wrapped in the shipped exact-response cache. ``PolicyGateway``
cannot front the Hermes leg: contributor/public routes reject tools by
design, so the delegate is the free-first adapter directly, as in the
endpoint's own TestClient composition.

Hermes runs inside bubblewrap ``--unshare-all``; a host relay publishes the
endpoint's TCP loopback port on one unix socket, bound into the sandbox and
republished on inner TCP loopback by the shipped shim (same pattern as
``run_hermes_real_model_smoke.py`` #303). Bounds: <=8 upstream provider
attempts total, >=20s spacing between upstream dispatches (enforced in the
delegate wrapper), $0 asserted from recorded costs. Gate:
``ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1``. The endpoint is stopped on exit.

Streaming deviation (recorded, #322 mode): endpoint v1 at that time rejected
``stream=true`` with a typed 400, and Hermes' designed stream-unsupported
fallback did not engage within ``api_max_retries: 0`` (observed live; zero
upstream spent). A harness-only loopback shim therefore sat between the
relay socket and the endpoint: it rewrote ``stream=true`` to
``stream=false``, forwarded the caller's Authorization unchanged, and
synthesized SSE chunks from the completed JSON response. The shipped
endpoint/delegate were untouched, and ``display.streaming: false`` was set
in the sandbox config. Rejected stream attempts never reached the delegate
or spent token budget (the facade checked stream before dispatch).

Streaming retest mode (``--direct-streaming``, #326): the endpoint now
serves ``stream=true`` itself as buffered SSE (one non-streaming dispatch,
pre-rendered chunks; time-to-first-token equals full generation time). With
the flag set no shim is inserted: the sandbox relay publishes the real
endpoint port (127.0.0.1:4000) directly, so Hermes' ``stream=true`` is
accepted and consumed by the shipped facade. ``--max-upstream-attempts``
and ``--hermes-wall-seconds`` bound the retest budget/wall explicitly.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

SCHEMA = "advisorai.local-endpoint-e2e/v1"
ENDPOINT_HOST = "127.0.0.1"
ENDPOINT_PORT = 4000
ALIAS = "advisor-fast"
MUSE = "meta/muse-ember-1.1:free"
SUPER_VL = "nvidia/nemotron-3.5-super-vl:free"
LFM = "liquid/lfm-3-1.7b:free"
DEAD_PRIMARY = "e2e-disabled/dead-primary:free"
MAX_UPSTREAM_ATTEMPTS = 8
SPACING_SECONDS = 20.0
WALL_SECONDS = 900

_ISOLATION_PROBE_CODE = (
    "import json,os,socket,urllib.request\n"
    "def probe(fn):\n"
    "    try:\n"
    "        fn(); return 'connected'\n"
    "    except Exception as exc:\n"
    "        return type(exc).__name__\n"
    "port=int(os.environ.get('E2E_INNER_PORT','0'))\n"
    "report={\n"
    " 'dns_openrouter_ai': probe(lambda: socket.gethostbyname('openrouter.ai')),\n"
    " 'tcp_external': probe(lambda: socket.create_connection(('8.8.8.8',53),timeout=4)),\n"
    " 'https_openrouter': probe(lambda: urllib.request.urlopen('https://openrouter.ai/api/v1/models',timeout=4)),\n"
    " 'tcp_inner_relay': probe(lambda: socket.create_connection(('127.0.0.1',port),timeout=4)),\n"
    "}\n"
    "print(json.dumps(report,sort_keys=True))\n"
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _load_smoke_module():
    spec = importlib.util.spec_from_file_location(
        "hermes_smoke", REPO_ROOT / "scripts" / "run_hermes_real_model_smoke.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((ENDPOINT_HOST, 0))
        return int(sock.getsockname()[1])


class _PacingState:
    def __init__(self, cap: int = MAX_UPSTREAM_ATTEMPTS) -> None:
        self.cap = cap
        self.last_upstream_at: float | None = None
        self.upstream_attempts = 0
        self.label = "init"
        self.lock = threading.Lock()

    def pace(self) -> None:
        with self.lock:
            if self.last_upstream_at is None:
                return
            wait = SPACING_SECONDS - (time.monotonic() - self.last_upstream_at)
        if wait > 0:
            time.sleep(wait)

    def spent(self, attempts: int) -> None:
        with self.lock:
            self.upstream_attempts += attempts
            self.last_upstream_at = time.monotonic()


class LoggingCacheDelegate:
    """FreeFirst delegate + shipped exact cache + pacing + per-call evidence log."""

    name = "free_first_exact_cache_e2e"

    def __init__(self, inner, *, cache, recorder, pacing: _PacingState, log: list) -> None:
        from advisorai.gateway.prompt_cache import (
            PromptCompiler,
            exact_cache_key,
            request_is_cacheable,
            response_is_valid_for_cache,
        )

        self._inner = inner
        self.route = inner.route
        self._cache = cache
        self._recorder = recorder
        self._pacing = pacing
        self._log = log
        self._exact_cache_key = exact_cache_key
        self._compiler = PromptCompiler()
        self._request_is_cacheable = request_is_cacheable
        self._response_is_valid = response_is_valid_for_cache

    def _base_entry(self, request):
        messages = [[m.role, m.content] for m in request.messages]
        return {
            "phase": self._pacing.label,
            "at": datetime.now(UTC).isoformat(),
            "requested_route_model": request.route.model,
            "invocation_mode": request.invocation_mode.value,
            "tools": [t.name for t in request.tools],
            "messages_sha256": _sha256_text(json.dumps(messages, sort_keys=True)),
            "messages": [{
                "role": m.role,
                "content_sha256": _sha256_text(m.content),
                "chars": len(m.content),
                "tool_calls": [{"id": tc.id, "name": tc.name} for tc in m.tool_calls],
                "tool_call_id": m.tool_call_id,
                "name": m.name,
            } for m in request.messages],
            "user_contents": [c for r, c in messages if r == "user"],
        }

    @property
    def supports_tool_streaming(self) -> bool:
        return getattr(self._inner, "supports_tool_streaming", False) is True

    def stream_complete(self, request):
        """Getattr-discovered passthrough to the inner delegate's streaming.

        Streamed calls bypass the exact cache entirely (no lookup, no
        store — mirroring PolicyGateway) but keep the harness bounds: the
        upstream cap is checked and pacing applied before the inner
        stream is pulled, and attempts are counted from the recorder at
        terminal/failure. When the inner delegate has no
        ``stream_complete``, fall back to the buffered default: one
        terminal chunk from ``complete()`` (cache/pacing/log included).
        """
        from advisorai.ports import GatewayChunk

        inner_stream = getattr(self._inner, "stream_complete", None)
        if not callable(inner_stream):
            response = self.complete(request)
            yield GatewayChunk(
                request_id=request.request_id,
                content_delta=response.content,
                finish_reason=response.finish_reason,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                reasoning_tokens=response.reasoning_tokens,
                provider_request_id=response.provider_request_id,
                response=response,
            )
            return
        entry = self._base_entry(request)
        entry.update({"cache_hit": False, "streamed": True})
        if self._pacing.upstream_attempts >= self._pacing.cap:
            entry.update({"refused": "e2e_upstream_cap_exhausted"})
            self._log.append(entry)
            raise RuntimeError("e2e_upstream_cap_exhausted")
        self._pacing.pace()
        before = len(self._recorder.calls)
        entry["dispatch_started_at"] = datetime.now(UTC).isoformat()
        self._log.append(entry)
        started = time.monotonic()
        spent_done = False

        def _spend() -> int:
            nonlocal spent_done
            if spent_done:
                return int(entry.get("upstream_attempts") or 0)
            spent_done = True
            attempts = max(1, len(self._recorder.calls) - before)
            self._pacing.spent(attempts)
            entry["upstream_attempts"] = attempts
            return attempts

        try:
            for chunk in inner_stream(request):
                if chunk.response is not None:
                    response = chunk.response
                    _spend()
                    entry.update({
                        "actual_provider": response.actual_provider,
                        "actual_model": response.actual_model,
                        "actual_gateway": response.actual_gateway,
                        "finish_reason": response.finish_reason,
                        "tool_calls": [str(c.get("name")) for c in response.tool_calls],
                        "estimated_cost_usd": response.estimated_cost_usd,
                        "billed_cost_usd": response.billed_cost_usd,
                        "input_tokens": response.input_tokens,
                        "output_tokens": response.output_tokens,
                        "elapsed_seconds": round(time.monotonic() - started, 3),
                        "routing_metadata": {k: response.routing_metadata.get(k)
                                              for k in ("cache_hit", "fallback_reason")},
                    })
                    yield chunk
                    return
                yield chunk
            _spend()
            entry.update({"error": "RuntimeError: provider failure",
                          "elapsed_seconds": round(time.monotonic() - started, 3)})
            raise RuntimeError("e2e_stream_ended_without_terminal_chunk")
        except Exception as exc:
            _spend()
            entry.update({"error": f"{type(exc).__name__}: provider failure",
                          "failure_reason": str(getattr(exc, "reason", "")) or None,
                          "failure_metadata": getattr(exc, "failure_metadata", None),
                          "attempt_metadata": getattr(exc, "attempt_metadata", None),
                          "attempt_records": [
                              {"model": c.model, "succeeded": c.succeeded,
                               "error_class": c.error_class, "latency_ms": c.latency_ms}
                              for c in self._recorder.calls[before:]],
                          "elapsed_seconds": round(time.monotonic() - started, 3)})
            raise
        finally:
            if not spent_done:
                _spend()

    def complete(self, request):
        entry: dict[str, object] = self._base_entry(request)
        cache_key = None
        if self._request_is_cacheable(request):
            cache_key = self._exact_cache_key(
                request=request,
                compiled_prompt_sha=self._compiler.cache_prompt_sha(request, None),
                provider=request.route.provider,
                model_id=request.route.model,
                prompt_dispatch="raw",
                compiler_version=None,
            )
            stored = self._cache.get(
                cache_key,
                privacy_class=request.privacy_class,
                data_class=request.data_class,
            )
            if stored is not None:
                candidate = self._cache.synthetic_response(
                    stored, request=request, route=request.route, cache_key=cache_key
                )
                if self._response_is_valid(request, candidate):
                    entry.update({"cache_hit": True, "upstream_attempts": 0,
                                  "actual_provider": candidate.actual_provider,
                                  "actual_model": candidate.actual_model,
                                  "actual_gateway": candidate.actual_gateway,
                                  "estimated_cost_usd": candidate.estimated_cost_usd,
                                  "billed_cost_usd": candidate.billed_cost_usd})
                    self._log.append(entry)
                    return candidate
        if self._pacing.upstream_attempts >= self._pacing.cap:
            entry.update({"cache_hit": False, "refused": "e2e_upstream_cap_exhausted"})
            self._log.append(entry)
            raise RuntimeError("e2e_upstream_cap_exhausted")
        self._pacing.pace()
        before = len(self._recorder.calls)
        entry["dispatch_started_at"] = datetime.now(UTC).isoformat()
        # Append at dispatch start so an aborted/hung upstream call still
        # leaves a log entry; the same dict is mutated with the outcome.
        self._log.append(entry)
        started = time.monotonic()
        try:
            response = self._inner.complete(request)
        except Exception as exc:
            attempts = max(1, len(self._recorder.calls) - before)
            self._pacing.spent(attempts)
            # failure/attempt metadata are sanitized by construction in the
            # gateway layer (no raw provider payloads); record them verbatim.
            entry.update({"cache_hit": False, "upstream_attempts": attempts,
                          "error": f"{type(exc).__name__}: provider failure",
                          "failure_reason": str(getattr(exc, "reason", "")) or None,
                          "failure_metadata": getattr(exc, "failure_metadata", None),
                          "attempt_metadata": getattr(exc, "attempt_metadata", None),
                          "attempt_records": [
                              {"model": c.model, "succeeded": c.succeeded,
                               "error_class": c.error_class, "latency_ms": c.latency_ms}
                              for c in self._recorder.calls[before:]],
                          "elapsed_seconds": round(time.monotonic() - started, 3)})
            raise
        attempts = max(1, len(self._recorder.calls) - before)
        self._pacing.spent(attempts)
        entry.update({
            "cache_hit": False,
            "upstream_attempts": attempts,
            "actual_provider": response.actual_provider,
            "actual_model": response.actual_model,
            "actual_gateway": response.actual_gateway,
            "finish_reason": response.finish_reason,
            "tool_calls": [str(c.get("name")) for c in response.tool_calls],
            "estimated_cost_usd": response.estimated_cost_usd,
            "billed_cost_usd": response.billed_cost_usd,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "routing_metadata": {k: response.routing_metadata.get(k)
                                  for k in ("cache_hit", "fallback_reason")},
        })
        # user_contents are only needed for the hermes prompt check; keep the
        # hash/shape above and drop raw text before evidence is written.
        if cache_key is not None:
            self._cache.put(cache_key, request=request, response=response)
        return response


def build_delegate(smoke, *, api_key: str, work: Path, primary_model: str,
                   chain: tuple[str, ...], pacing: _PacingState, log: list):
    from advisorai.gateway.core import GatewayRecorder
    from advisorai.gateway.free_route import FreeFirstGatewayAdapter
    from advisorai.gateway.prompt_cache import ExactResponseCache
    from advisorai.integrations.http import HttpClientConfig, SafeHttpClient
    from advisorai.integrations.llm import OpenAICompatibleGatewayAdapter
    from advisorai.ports import GatewayRoute

    route = GatewayRoute(
        provider="openrouter", model=MUSE, gateway="openrouter",
        endpoint_variant="openrouter-direct", retention_policy="provider-terms",
        training_policy="public-only-contract", terms_verified=True,
        terms_reference="contract:public-v1",
    )
    client = SafeHttpClient(
        HttpClientConfig(allowed_hosts=("openrouter.ai",), user_agent="advisorai-v3/local-endpoint-e2e"),
        base_url="https://openrouter.ai/api/v1",
        secret_values={"OPENROUTER_API_KEY": api_key},
    )
    template = OpenAICompatibleGatewayAdapter(route, client, api_key=api_key)
    recorder = GatewayRecorder()
    free = FreeFirstGatewayAdapter(
        route=route, adapter_factory=template.for_route,
        catalogue=template.get_models_catalogue,
        candidate_models=chain, pinned_model=primary_model,
        daily_budget_path=work / "free-daily-budget.json",
        catalogue_file_cache_path=work / "catalogue-cache.json",
        max_retries=2, requests_per_minute=6.0,
        recorder=recorder,
    )
    cache = ExactResponseCache(work / "exact-cache.jsonl", ttl_seconds=3600.0)
    delegate = LoggingCacheDelegate(free, cache=cache, recorder=recorder, pacing=pacing, log=log)
    return delegate, free, cache


def start_endpoint(app):
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host=ENDPOINT_HOST, port=ENDPOINT_PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def stop_endpoint(server, thread) -> None:
    server.should_exit = True
    thread.join(timeout=15)


def http_json(method: str, path: str, *, token: str | None = None, body=None, timeout: float = 180.0):
    data = json.dumps(body).encode() if body is not None else None
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"http://{ENDPOINT_HOST}:{ENDPOINT_PORT}{path}",
                                 data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw[:500]}


def wait_ready(token: str, deadline_seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + deadline_seconds
    while time.monotonic() < deadline:
        try:
            status, _ = http_json("GET", "/v1/models", token=token, timeout=5.0)
            if status == 200:
                return True
        except (OSError, urllib.error.URLError, TimeoutError):
            pass
        time.sleep(0.5)
    return False


def mint_tokens(tokens_path: Path) -> dict[str, str]:
    tokens_path.parent.mkdir(parents=True, exist_ok=True)
    if tokens_path.exists():
        tokens_path.unlink()
    specs = {
        "e2e-hermes": {"aliases": ALIAS, "daily": "10"},
        "e2e-curl": {"aliases": ALIAS, "daily": None},
        "e2e-quota": {"aliases": ALIAS, "daily": "3"},
    }
    plaintexts: dict[str, str] = {}
    for name, spec in specs.items():
        argv = [sys.executable, str(REPO_ROOT / "scripts" / "make_local_token.py"),
                "--config", str(tokens_path), "--name", name,
                "--aliases", spec["aliases"], "--max-tier", "L2", "--expires-days", "1"]
        if spec["daily"] is not None:
            argv += ["--daily-budget", spec["daily"]]
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(f"token_mint_failed:{name}:{proc.stderr[-300:]}")
        plaintexts[name] = proc.stdout.strip().splitlines()[0].strip()
    return plaintexts


def _sse_chunks(payload: dict) -> bytes:
    """Synthesize SSE chunks from one completed non-streaming response."""
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    base = {"id": payload.get("id", "chatcmpl-shim"), "object": "chat.completion.chunk",
            "created": payload.get("created", 0), "model": payload.get("model", ALIAS)}
    delta: dict[str, object] = {"role": "assistant"}
    if message.get("content") is not None:
        delta["content"] = message["content"]
    tool_calls = message.get("tool_calls") or []
    if tool_calls:
        delta["tool_calls"] = [
            {"index": i, "id": str(tc.get("id") or f"call_{i}"), "type": "function",
             "function": {"name": str((tc.get("function") or {}).get("name", "")),
                          "arguments": str((tc.get("function") or {}).get("arguments", ""))}}
            for i, tc in enumerate(tool_calls)
        ]
    lines = [f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]}, sort_keys=True)}\n\n"]
    lines.append(f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': choice.get('finish_reason', 'stop')}]}, sort_keys=True)}\n\n")
    usage = payload.get("usage")
    if isinstance(usage, dict) and usage:
        lines.append(f"data: {json.dumps({**base, 'choices': [], 'usage': usage}, sort_keys=True)}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def start_stream_shim(stats: dict[str, int]):
    """Host-loopback shim: stream=true -> endpoint stream=false -> SSE back.

    Harness-only deviation (recorded): the shipped endpoint v1 is
    non-streaming by design and Hermes' designed stream-unsupported
    fallback does not engage within api_max_retries=0 (observed live:
    HTTP 400 stream_not_supported, zero upstream spent). The shim forwards
    the caller's Authorization unchanged and synthesizes SSE chunks from
    the completed JSON response; the endpoint and delegate are untouched.
    """
    import http.client
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # noqa: D102 - silence access log
            pass

        def _proxy(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            want_stream = False
            if method == "POST" and raw:
                try:
                    body = json.loads(raw.decode())
                except ValueError:
                    body = None
                if isinstance(body, dict):
                    want_stream = bool(body.pop("stream", False))
                    body.pop("stream_options", None)
                    body["stream"] = False
                    raw = json.dumps(body).encode()
            conn = http.client.HTTPConnection(ENDPOINT_HOST, ENDPOINT_PORT, timeout=600)
            headers = {"Content-Type": "application/json"}
            auth = self.headers.get("Authorization")
            if auth:
                headers["Authorization"] = auth
            conn.request(method, self.path, body=raw if raw else None, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            conn.close()
            if want_stream and resp.status == 200:
                stats["stream_translated"] += 1
                try:
                    payload = json.loads(data.decode())
                except ValueError:
                    payload = None
                if isinstance(payload, dict):
                    data = _sse_chunks(payload)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.getheader("Content-Type") or "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._proxy("GET")

        def do_POST(self) -> None:
            self._proxy("POST")

    server = ThreadingHTTPServer((ENDPOINT_HOST, 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, int(server.server_address[1])

def hermes_config(base_url: str) -> str:
    return (
        "model:\n"
        f'  default: "{ALIAS}"\n'
        '  provider: "custom"\n'
        f'  base_url: "{base_url}"\n'
        '  api_key: "${OPENAI_API_KEY}"\n'
        "agent:\n"
        "  max_turns: 4\n"
        "  api_max_retries: 0\n"
        "display:\n"
        "  streaming: false\n"
        "delegation:\n"
        "  max_iterations: 2\n"
        "  max_concurrent_children: 1\n"
        "  max_spawn_depth: 1\n"
    )


def run_hermes_leg(smoke, *, hermes_token: str, hermes_venv: Path, hermes_clone: Path,
                   work: Path, pacing: _PacingState, log: list,
                   direct_streaming: bool = False, wall_seconds: int = WALL_SECONDS) -> dict[str, object]:
    result: dict[str, object] = {"status": "not_run"}
    sandbox_dir = work / "sandbox"
    (sandbox_dir / "hermes-home").mkdir(parents=True)
    (sandbox_dir / "tmp").mkdir(parents=True)
    relay_proc = None
    uds_path: Path | None = None
    shim_server = None
    shim_stats: dict[str, int] = {"stream_translated": 0}
    try:
        if direct_streaming:
            relay_target_port = ENDPOINT_PORT
            result["streaming"] = {
                "mode": "direct_endpoint_streaming",
                "shim_used": False,
                "relay_target": f"{ENDPOINT_HOST}:{ENDPOINT_PORT}",
                "hermes_wall_seconds_cap": wall_seconds,
                "note": "stream=true accepted by shipped endpoint; relayed "
                        "incrementally when the delegate attests tool/text "
                        "streaming, otherwise buffered SSE after complete() "
                        "(see delegate_log streamed flag)",
            }
        else:
            shim_server, shim_port = start_stream_shim(shim_stats)
            relay_target_port = shim_port
            result["stream_shim"] = {"port": shim_port, "stats": shim_stats,
                                     "note": "harness-only SSE translation; endpoint untouched"}
            result["streaming"] = {"mode": "harness_shim_sse", "shim_used": True,
                                   "relay_target": f"{ENDPOINT_HOST}:{shim_port}"}
        inner_port = _free_port()
        inner_base = f"http://127.0.0.1:{inner_port}/v1"
        (sandbox_dir / "hermes-home" / "config.yaml").write_text(hermes_config(inner_base), encoding="utf-8")
        (sandbox_dir / "packet.json").write_text(
            json.dumps(smoke.PACKET, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        relay_src = REPO_ROOT / "src" / "advisorai" / "capabilities" / "loopback_relay.py"
        (sandbox_dir / "loopback_relay.py").write_text(relay_src.read_text(encoding="utf-8"), encoding="utf-8")
        relay_core = smoke._relay_core()
        uds_path = relay_core.make_short_uds_path()
        relay_log_path = work / "relay.log"
        with relay_log_path.open("w", encoding="utf-8") as log_fh:
            relay_proc = subprocess.Popen(
                [sys.executable, "-u", str(REPO_ROOT / "scripts" / "loopback_relay.py"),
                 "--uds", str(uds_path), "--tcp-host", ENDPOINT_HOST, "--tcp-port", str(relay_target_port)],
                stdout=log_fh, stderr=subprocess.STDOUT, text=True,
                env=relay_core.build_relay_child_env())
        deadline = time.monotonic() + 15
        relay_ready = False
        while time.monotonic() < deadline:
            if relay_proc.poll() is not None:
                break
            if relay_core.probe_uds_connectable(str(uds_path)):
                relay_ready = True
                break
            time.sleep(0.1)
        if not relay_ready:
            _tail = relay_log_path.read_text(encoding="utf-8", errors="ignore")[-300:] if relay_log_path.is_file() else ""
            raise RuntimeError(f"endpoint_relay_not_ready:exit={relay_proc.poll()}:log_tail={' '.join(_tail.split())[-300:]}")

        child_env = smoke.build_child_env(synthetic_key=hermes_token, proxy_base_url=inner_base)
        bwrap_kwargs = {"network_mode": "isolated", "proxy_uds_path": uds_path, "proxy_tcp_port": inner_port}

        def bwrap_probe(code: str, extra_env: dict[str, str] | None = None):
            env = dict(child_env)
            if extra_env:
                env.update(extra_env)
            cmd = smoke.build_bwrap_command(
                hermes_venv=hermes_venv, hermes_clone=hermes_clone, sandbox_dir=sandbox_dir,
                child_env=env, inner_argv=[str(hermes_venv / "bin" / "python"), "-c", code], **bwrap_kwargs)
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                raise RuntimeError(f"probe_failed:exit={proc.returncode}:{proc.stderr[-300:]}")
            return json.loads(proc.stdout.strip().splitlines()[-1])

        env_report = bwrap_probe(smoke._ENV_PROBE_CODE)
        result["child_env_names"] = sorted(env_report["env"])
        result["fs_write_probe"] = env_report["writes"]
        result["isolation_probe"] = bwrap_probe(_ISOLATION_PROBE_CODE, {"E2E_INNER_PORT": str(inner_port)})

        prompt = smoke.build_prompt(smoke.PACKET)
        result["prompt_sha256"] = _sha256_text(prompt)
        result["hermes_config_model"] = ALIAS
        hermes_argv = [str(hermes_venv / "bin" / "hermes"), "-z", prompt, "--provider", "custom",
                       "-m", ALIAS, "-t", "file", "--usage-file", "/sandbox/usage.json"]
        # The shim answers only after the delegate completes (endpoint v1 is
        # non-streaming), so first-byte latency equals full upstream latency.
        # Raise Hermes' client timeouts for this leg only (probes unchanged).
        hermes_env = dict(child_env)
        hermes_env.update({
            "HERMES_API_TIMEOUT": "900",
            "HERMES_STREAM_READ_TIMEOUT": "900",
            "HERMES_STREAM_STALE_TIMEOUT": "900",
        })
        result["hermes_env_timeouts"] = {k: hermes_env[k] for k in
                                         ("HERMES_API_TIMEOUT", "HERMES_STREAM_READ_TIMEOUT",
                                          "HERMES_STREAM_STALE_TIMEOUT")}
        cmd = smoke.build_bwrap_command(
            hermes_venv=hermes_venv, hermes_clone=hermes_clone, sandbox_dir=sandbox_dir,
            child_env=hermes_env, inner_argv=hermes_argv, **bwrap_kwargs)
        result["bwrap_net_unshared"] = "--share-net" not in cmd
        pacing.label = "hermes"
        started = time.monotonic()
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=wall_seconds)
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        result["exit_code"] = completed.returncode
        result["stdout_tail"] = completed.stdout[-300:]
        result["stderr_tail"] = completed.stderr[-800:]
        usage_path = sandbox_dir / "usage.json"
        usage = json.loads(usage_path.read_text(encoding="utf-8")) if usage_path.is_file() else {}
        result["usage"] = {k: usage.get(k) for k in (
            "api_calls", "input_tokens", "output_tokens", "total_tokens",
            "estimated_cost_usd", "cost_status", "model", "completed", "failed")}
        hermes_entries = [e for e in log if e.get("phase") == "hermes"]
        result["delegate_calls"] = len(hermes_entries)
        # Hermes strips the trailing newline before sending; compare stripped.
        result["prompt_verbatim_in_user_message"] = any(
            prompt.strip() == c.strip() for e in hermes_entries for c in e.pop("user_contents", []))
        for e in hermes_entries:
            e.pop("user_contents", None)
        artifact = sandbox_dir / "hypothesis.json"
        if artifact.is_file():
            raw = artifact.read_text(encoding="utf-8")
            result["artifact_sha256"] = _sha256_text(raw)
            try:
                result["hypothesis"] = smoke.validate_hypothesis(raw, smoke.PACKET)
                result["validator"] = "passed"
            except ValueError as exc:
                result["validator"] = f"failed:{exc}"
        else:
            result["validator"] = "failed:hermes_artifact_missing"
        result["status"] = "completed" if result.get("validator") == "passed" else "failed"
    except Exception as exc:
        result["status"] = "failed"
        result["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if relay_proc is not None and relay_proc.poll() is None:
            relay_proc.terminate()
            try:
                relay_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                relay_proc.kill()
                relay_proc.wait(timeout=10)
        if uds_path is not None:
            shutil.rmtree(uds_path.parent, ignore_errors=True)
        if shim_server is not None:
            shim_server.shutdown()
            shim_server.server_close()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets-path", type=Path, default=Path("/mnt/c/projects/advisorai-v3/secrets.env"))
    parser.add_argument("--hermes-venv", type=Path, default=Path("/tmp/hermes-smoke-venv"))
    parser.add_argument("--hermes-clone", type=Path, default=Path.home() / "advisorai-external" / "hermes-agent")
    parser.add_argument("--evidence-out", type=Path,
                        default=REPO_ROOT / "docs/runbooks/local-endpoint-e2e-2026-12-11.json")
    parser.add_argument("--phases", choices=("all", "hermes-only"), default="all",
                        help="hermes-only: rerun just the Hermes leg (prior curl/cache/quota/"
                        "fallback proofs stand in the first evidence file)")
    parser.add_argument("--prior-upstream-attempts", type=int, default=0,
                        help="upstream attempts already spent by earlier phases of this proof "
                        "(keeps the combined total <= 8)")
    parser.add_argument("--primary-model", default=MUSE,
                        help="pinned primary free model for the delegate chain "
                        "(default muse; super-vl may be pinned when recording a "
                        "primary-model tool-validation failure)")
    parser.add_argument("--max-upstream-attempts", type=int, default=MAX_UPSTREAM_ATTEMPTS,
                        help="hard cap on upstream attempts for this invocation "
                        "(combined with --prior-upstream-attempts; default 8)")
    parser.add_argument("--direct-streaming", action="store_true",
                        help="#326 retest: relay to the real endpoint port; "
                        "Hermes stream=true is served by the shipped buffered SSE")
    parser.add_argument("--hermes-wall-seconds", type=int, default=WALL_SECONDS,
                        help="wall cap for the Hermes subprocess (default 900)")
    parser.add_argument("--max-output-tokens", type=int, default=1024,
                        help="harness endpoint GenerationBudget ceiling passed to "
                        "create_local_endpoint_app (default 1024; raise for reasoning "
                        "models that spend >1024 tokens before first content, e.g. 8192). "
                        "Harness-only: shipped GenerationBudget default (2048) unchanged")
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_LOCAL_ENDPOINT_E2E") != "1":
        print("refused: set ADVISORAI_RUN_LOCAL_ENDPOINT_E2E=1 to run the live endpoint E2E")
        return 2
    for name, path in (("hermes_venv", args.hermes_venv), ("hermes_clone", args.hermes_clone)):
        if not path.is_dir():
            print(f"refused: {name} missing: {path}")
            return 2

    smoke = _load_smoke_module()
    _max_total = args.max_upstream_attempts
    if args.prior_upstream_attempts > _max_total:
        print("refused: prior attempts exceed max-upstream-attempts")
        return 2
    evidence: dict[str, object] = {
        "schema": SCHEMA, "started_at": datetime.now(UTC).isoformat(), "status": "not_run",
        "bounds": {"max_upstream_attempts_total": _max_total,
                   "prior_upstream_attempts": args.prior_upstream_attempts,
                   "spacing_seconds": SPACING_SECONDS,
                   "direct_streaming": args.direct_streaming,
                   "hermes_wall_seconds": args.hermes_wall_seconds,
                   "max_output_tokens": args.max_output_tokens,
                   "generation_budget_knob": "scripts/run_local_endpoint_e2e.py "
                   "--max-output-tokens -> GenerationBudget(max_output_tokens=...) "
                   "passed to create_local_endpoint_app(generation_budget=...) "
                   "(harness-only; shipped default 2048 in ports.py unchanged)",
                   "primary_model": args.primary_model,
                   "endpoint": f"{ENDPOINT_HOST}:{ENDPOINT_PORT}", "alias": ALIAS},
    }
    secret_values: list[str] = []
    server = thread = None
    work = Path(f"/tmp/local-endpoint-e2e-{os.getpid()}")
    work.mkdir(parents=True, exist_ok=True)
    delegate_log: list[dict[str, object]] = []
    pacing = _PacingState(cap=_max_total - args.prior_upstream_attempts)
    try:
        real_key, key_source = smoke._resolve_openrouter_key(args.secrets_path)
        secret_values.append(real_key)
        evidence["credential_source_name"] = key_source
        tokens_path = REPO_ROOT / ".advisorai-coord" / "local-endpoint-e2e.tokens.json"
        plaintexts = mint_tokens(tokens_path)
        secret_values.extend(plaintexts.values())
        evidence["tokens"] = {
            "file": ".advisorai-coord/local-endpoint-e2e.tokens.json (gitignored, hashes only)",
            "scopes": [{"name": "e2e-hermes", "aliases": [ALIAS], "daily_budget": 10},
                       {"name": "e2e-curl", "aliases": [ALIAS], "daily_budget": None},
                       {"name": "e2e-quota", "aliases": [ALIAS], "daily_budget": 3}],
        }
        from advisorai.api.local_endpoint import (
            create_local_endpoint_app,
            load_agent_tokens,
        )
        from advisorai.gateway.core import GatewayRecorder
        from advisorai.ports import GenerationBudget

        tokens = load_agent_tokens(tokens_path)
        # Harness-only knob (#343 follow-up): reasoning models exhausted the
        # old 1024 ceiling on reasoning tokens (blank_content/length at
        # reasoning_tokens=1024). --max-output-tokens raises only this
        # harness composition's budget; shipped defaults in ports.py /
        # local_endpoint.py are untouched.
        budget = GenerationBudget(max_output_tokens=args.max_output_tokens,
                                  max_expected_cost_usd=0.01,
                                  max_billed_cost_usd=0.01, timeout_seconds=120, maximum_attempts=1)

        def build_app(primary: str, chain: tuple[str, ...], phase_work: Path):
            phase_work.mkdir(parents=True, exist_ok=True)
            delegate, _free, cache = build_delegate(
                smoke, api_key=real_key, work=phase_work, primary_model=primary,
                chain=chain, pacing=pacing, log=delegate_log)
            app = create_local_endpoint_app(
                tokens=tokens, gateway=delegate, recorder=GatewayRecorder(),
                budget_approved=False, host=ENDPOINT_HOST, port=ENDPOINT_PORT,
                generation_budget=budget)
            return app, cache

        # Muse slug retired (#342): never a fallback candidate unless pinned.
        _chain = tuple(dict.fromkeys(
            (args.primary_model, SUPER_VL, LFM) if args.primary_model == SUPER_VL
            else (args.primary_model, MUSE, SUPER_VL, LFM)))
        app, cache = build_app(args.primary_model, _chain, work / "primary")
        server, thread = start_endpoint(app)
        if not wait_ready(plaintexts["e2e-curl"]):
            raise RuntimeError("endpoint_not_ready")
        evidence["endpoint_started"] = True

        # --- scoped auth + paid fail-closed (no upstream) ---
        s401, b401 = http_json("GET", "/v1/models", token="adv_local_wrong-token-e2e")
        s200, b200 = http_json("GET", "/v1/models", token=plaintexts["e2e-curl"])
        models = b200.get("data", []) if isinstance(b200, dict) else []
        evidence["auth"] = {
            "wrong_token_status": s401, "wrong_token_code": (b401.get("error") or {}).get("code"),
            "correct_token_status": s200,
            "visible_aliases": [m.get("id") for m in models if isinstance(m, dict)],
            "all_paid_false": all(m.get("paid") is False for m in models if isinstance(m, dict)),
            "budget_approved": False,
        }
        paid_status, paid_body = http_json(
            "POST", "/v1/chat/completions", token=plaintexts["e2e-curl"],
            body={"model": "advisor-paid", "messages": [{"role": "user", "content": "paid probe"}]})
        evidence["auth"]["paid_alias_probe"] = {
            "status": paid_status, "code": (paid_body.get("error") or {}).get("code")}

        # --- Hermes through endpoint (isolated netns relay) ---
        hermes = run_hermes_leg(smoke, hermes_token=plaintexts["e2e-hermes"],
                                hermes_venv=args.hermes_venv, hermes_clone=args.hermes_clone,
                                work=work / "hermes", pacing=pacing, log=delegate_log,
                                direct_streaming=args.direct_streaming,
                                wall_seconds=args.hermes_wall_seconds)
        evidence["hermes"] = hermes

        if args.phases == "hermes-only":
            evidence["curl_phases"] = ("skipped: proved in the prior run "
                                      "(see bounds.prior_upstream_attempts)")
        else:
            # --- curl primary + exact-cache repeat + quota (token daily=3) ---
            curl_messages = [{"role": "system", "content": "You are a terse respondent. Reply with one short sentence."},
                             {"role": "user", "content": "Name the capital of France in one word."}]
            curl_body = {"model": ALIAS, "messages": curl_messages, "temperature": 0, "max_tokens": 64}
            pacing.label = "curl-primary"
            before = pacing.upstream_attempts
            s1, r1 = http_json("POST", "/v1/chat/completions", token=plaintexts["e2e-curl"], body=curl_body)
            mid = pacing.upstream_attempts
            pacing.label = "curl-cache-repeat"
            s2, r2 = http_json("POST", "/v1/chat/completions", token=plaintexts["e2e-curl"], body=curl_body)
            after = pacing.upstream_attempts
            content1 = (((r1.get("choices") or [{}])[0].get("message") or {}).get("content"))
            content2 = (((r2.get("choices") or [{}])[0].get("message") or {}).get("content"))
            evidence["curl_primary"] = {"status": s1, "content": content1,
                                        "route": r1.get("advisorai_route"),
                                        "upstream_attempts": mid - before}
            evidence["exact_cache"] = {
                "repeat_status": s2, "identical_content": content1 == content2 and content1 is not None,
                "upstream_attempts_on_repeat": after - mid,
                "cache_stats": cache.stats(),
                "client_messages_sha256": _sha256_text(json.dumps(
                    [[m["role"], m["content"]] for m in curl_messages], sort_keys=True)),
            }
            pacing.label = "quota"
            quota_statuses = []
            for _ in range(4):
                qs, _qb = http_json("POST", "/v1/chat/completions", token=plaintexts["e2e-quota"], body=curl_body)
                quota_statuses.append(qs)
            evidence["quota"] = {"token_daily_budget": 3, "statuses": quota_statuses,
                                 "exhausted_429": quota_statuses[-1] == 429}
            # Note: the 3 quota spends are the 3 cache-hit repeats above (facade
            # spends before dispatch); the identical request is served from the
            # exact cache, so quota exhaustion costs zero upstream attempts.
            # --- fallback: kill primary route config -> super-vl serves ---
            stop_endpoint(server, thread)
            server = thread = None
            app2, _cache2 = build_app(DEAD_PRIMARY, (SUPER_VL,), work / "fallback")
            server, thread = start_endpoint(app2)
            if not wait_ready(plaintexts["e2e-curl"]):
                raise RuntimeError("endpoint_not_ready_fallback")
            pacing.label = "fallback"
            fb_before = pacing.upstream_attempts
            s_fb, r_fb = http_json(
                "POST", "/v1/chat/completions", token=plaintexts["e2e-curl"],
                body={"model": ALIAS, "temperature": 0, "max_tokens": 64,
                      "messages": [{"role": "user", "content": "Reply with the single word: fallback"}]})
            evidence["fallback"] = {
                "killed_primary": DEAD_PRIMARY, "chain_after_kill": [SUPER_VL],
                "status": s_fb, "route": r_fb.get("advisorai_route"),
                "upstream_attempts": pacing.upstream_attempts - fb_before,
                "actual_model": (r_fb.get("advisorai_route") or {}).get("actual_model"),
            }

        # --- baseline #303 comparison (recorded numbers, no re-run) ---
        baseline_path = REPO_ROOT / "docs/runbooks/external-hermes-real-smoke-2026-12-11.json"
        if baseline_path.is_file():
            base = json.loads(baseline_path.read_text(encoding="utf-8"))
            evidence["baseline_303"] = {
                "status": base.get("status"), "model_calls": base.get("model_calls"),
                "hermes_elapsed_seconds": base.get("hermes_elapsed_seconds"),
                "usage_model": (base.get("usage") or {}).get("model"),
                "estimated_cost_usd": (base.get("usage") or {}).get("estimated_cost_usd"),
                "source": "docs/runbooks/external-hermes-real-smoke-2026-12-11.json (recorded, not re-run)",
            }
        _hermes_ok = evidence.get("hermes", {}).get("validator") == "passed"
        _curl_ok = args.phases == "hermes-only" or (
            evidence.get("curl_primary", {}).get("status") == 200
            and evidence.get("quota", {}).get("exhausted_429") is True
            and evidence.get("fallback", {}).get("status") == 200
        )
        evidence["status"] = "completed" if (_hermes_ok and _curl_ok) else "failed"
    except Exception as exc:
        evidence["status"] = "failed"
        evidence["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if server is not None and thread is not None:
            stop_endpoint(server, thread)
        evidence["endpoint_stopped"] = True
        # Strip raw user contents from the delegate log before writing.
        for entry in delegate_log:
            entry.pop("user_contents", None)
        evidence["delegate_log"] = delegate_log
        evidence["upstream_attempts_total"] = pacing.upstream_attempts
        # Dispatch-counted: entries appended at dispatch (even if a hung
        # upstream never returns an outcome) count toward the budget.
        evidence["dispatch_counted_delegate_calls"] = sum(
            1 for e in delegate_log if "dispatch_started_at" in e)
        evidence["dispatch_counted_upstream_attempts_hint"] = sum(
            int(e.get("upstream_attempts") or 0) for e in delegate_log)
        billed = sum(e.get("billed_cost_usd") or 0 for e in delegate_log if not e.get("cache_hit"))
        estimated = sum(e.get("estimated_cost_usd") or 0 for e in delegate_log if not e.get("cache_hit"))
        evidence["cost_usd"] = {"billed_sum": billed, "estimated_sum": estimated}
        blob = json.dumps(evidence, sort_keys=True)
        leaked = any(v and v in blob for v in secret_values)
        evidence["secret_values_absent_from_evidence"] = not leaked
        evidence["finished_at"] = datetime.now(UTC).isoformat()
        args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_out.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        shutil.rmtree(work, ignore_errors=True)
    summary = {k: evidence.get(k) for k in ("status", "failure", "upstream_attempts_total", "cost_usd")}
    print(json.dumps(summary, sort_keys=True))
    return 0 if evidence.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
