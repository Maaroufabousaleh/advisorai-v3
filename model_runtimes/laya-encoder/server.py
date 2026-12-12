"""Loopback-only Laya sidecar: HTTP /v1/systemone over one pinned checkpoint.

Run with the sidecar venv (never the repo env — `laya`/`vegaml` require
`transformers>=5.17`, which conflicts with the repo pin):

    /tmp/omp-laya-venv/bin/python model_runtimes/laya-encoder/server.py \
        --host 127.0.0.1 --port 18765 --device cpu

Request/response use the upstream TypeSafe Jev shapes documented in
`laya.serve`: ``POST /v1/systemone {"model", "state", "questions"}`` ->
``{"model", "answers", "usage"}`` where each answer is the upstream
`Agent.predict` answer verbatim. Errors are typed JSON:
``{"error": {"type", "message"}}`` with 400 invalid_request,
401 unauthorized, 404 not_found, 405 method_not_allowed,
500 inference_failed, 503 not_ready.

Logs go to stdout only (one JSON line per event). No request content is
logged. The bind is loopback-only: non-loopback hosts are refused unless
`--allow-non-loopback` is passed *and* `LAYA_SIDECAR_API_KEY` is set.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MODEL_ID = "convaiinnovations/laya-typed-decisions"
REVISION = "4d97aac55f30519d9a992818523e81cd33eedc94"
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_BODY_BYTES = 1_000_000


def _log(event: dict[str, Any]) -> None:
    print(json.dumps(event, sort_keys=True), flush=True)


class Sidecar:
    """One pinned Laya encoder agent behind a lock (single forward pass)."""

    def __init__(self, *, device: str = "cpu") -> None:
        import laya

        self._lock = threading.Lock()
        self.agent = laya.Agent(MODEL_ID, device=device, revision=REVISION)
        self.device = str(getattr(self.agent, "device", device))
        self.model = MODEL_ID
        self.revision = REVISION
        self.loaded_at = time.time()

    @property
    def lock(self) -> threading.Lock:
        return self._lock

    def rss_bytes(self) -> int:
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024

    def predict(self, state: Any, questions: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            result = self.agent.predict(state, questions)
        usage = result.get("usage") or {}
        return {
            "model": self.model,
            "answers": result.get("answers") or {},
            "usage": {
                "input_tokens": int(usage.get("input_tokens", 0) or 0),
                "output_tokens": int(usage.get("output_tokens", 0) or 0),
            },
        }


def _error(status: int, error_type: str, message: str) -> tuple[int, dict[str, Any]]:
    return status, {"error": {"type": error_type, "message": message}}


def handle_systemone(sidecar: Sidecar | None, body: Any, *, authorized: bool) -> tuple[int, dict[str, Any]]:
    if not authorized:
        return _error(401, "unauthorized", "missing or invalid bearer token")
    if sidecar is None:
        return _error(503, "not_ready", "model is not loaded")
    if not isinstance(body, dict):
        return _error(400, "invalid_request", "body must be a JSON object")
    model = body.get("model")
    if model is not None and model != MODEL_ID:
        return _error(400, "invalid_request", f"model must be {MODEL_ID!r} or omitted")
    state = body.get("state")
    questions = body.get("questions")
    if not isinstance(state, (str, dict, list)) or not state:
        return _error(400, "invalid_request", "state must be a non-empty string, object, or list")
    if not isinstance(questions, dict) or not questions:
        return _error(400, "invalid_request", "questions must be a non-empty object")
    started = time.perf_counter()
    try:
        result = sidecar.predict(state, questions)
    except (ValueError, TypeError) as exc:
        return _error(400, "invalid_request", str(exc)[:500])
    except Exception as exc:  # boundary: inference failure -> typed 500
        _log({"event": "inference_failed", "error_type": type(exc).__name__})
        return _error(500, "inference_failed", "inference failed")
    _log({"event": "predict", "latency_ms": int((time.perf_counter() - started) * 1000), "questions": len(questions)})
    return 200, result


def make_handler(sidecar: Sidecar | None, api_key: str | None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # stdout logs only, sanitised
            _log({"event": "http", "message": format % args})

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self) -> bool:
            if not api_key:
                return True
            return self.headers.get("Authorization") == f"Bearer {api_key}"

        def do_GET(self) -> None:  # noqa: N802 - stdlib handler naming
            if self.path.split("?", 1)[0] != "/health":
                status, payload = _error(404, "not_found", "route not found")
                self._send(status, payload)
                return
            if sidecar is None:
                self._send(503, {"status": "not_ready"})
                return
            self._send(
                200,
                {
                    "status": "ready",
                    "model": sidecar.model,
                    "revision": sidecar.revision,
                    "device": sidecar.device,
                    "rss_bytes": sidecar.rss_bytes(),
                    "loaded_at": sidecar.loaded_at,
                },
            )

        def do_POST(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] != "/v1/systemone":
                status, payload = _error(404, "not_found", "route not found")
                self._send(status, payload)
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > _MAX_BODY_BYTES:
                status, payload = _error(400, "invalid_request", "request body too large")
                self._send(status, payload)
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else None
            except (ValueError, UnicodeDecodeError):
                status, payload = _error(400, "invalid_request", "body must be valid JSON")
                self._send(status, payload)
                return
            status, payload = handle_systemone(sidecar, body, authorized=self._authorized())
            self._send(status, payload)

        def _method_not_allowed(self) -> None:
            status, payload = _error(405, "method_not_allowed", "method not allowed")
            self._send(status, payload)

        do_PUT = _method_not_allowed
        do_DELETE = _method_not_allowed
        do_PATCH = _method_not_allowed

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--device", default=os.environ.get("LAYA_DEVICE", "cpu"))
    parser.add_argument("--allow-non-loopback", action="store_true")
    args = parser.parse_args(argv)

    api_key = os.environ.get("LAYA_SIDECAR_API_KEY") or None
    if args.host not in _LOOPBACK and not (args.allow_non_loopback and api_key):
        parser.error("refusing non-loopback bind without --allow-non-loopback and LAYA_SIDECAR_API_KEY")

    _log({"event": "loading", "model": MODEL_ID, "revision": REVISION, "device": args.device})
    started = time.perf_counter()
    sidecar = Sidecar(device=args.device)
    _log(
        {
            "event": "ready",
            "model": MODEL_ID,
            "revision": REVISION,
            "device": sidecar.device,
            "load_ms": int((time.perf_counter() - started) * 1000),
            "rss_bytes": sidecar.rss_bytes(),
            "host": args.host,
            "port": args.port,
        }
    )
    server = ThreadingHTTPServer((args.host, args.port), make_handler(sidecar, api_key))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
