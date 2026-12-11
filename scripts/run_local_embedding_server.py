"""Loopback OpenAI-compatible embedding server over LocalEmbeddingProvider.

RD-Agent 1.0.0 calls ``litellm.embedding(model=..., input=[...])`` with no
``api_base``/``api_key`` arguments (see
docs/plans/local-embedding-evidence-2026-12-11.md, option A), so routing
comes from LiteLLM env handling: model ``openai/<name>`` plus
``OPENAI_API_BASE``. This server is the local endpoint behind that env var
(directly, or behind the trial LiteLLM proxy).

Posture: binds 127.0.0.1 only, requires a non-empty dummy bearer key
(any value; content is ignored -- no secrets are read here), loads the
cached BGE-small weights via ``LocalEmbeddingProvider`` (fail-closed
offline if absent), and logs one ``EMBEDDINGS_REQUEST`` line per call so
the launcher can count calls proxy-side.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

MODEL_NAME = "bge-small-en-v1.5"


def create_app(provider: Any | None = None):
    """Build the FastAPI app; ``provider`` is injectable for tests."""

    if provider is None:
        from advisorai.research.local_embeddings import LocalEmbeddingProvider

        provider = LocalEmbeddingProvider()

    app = FastAPI(title="advisorai-local-embeddings")
    app.state.provider = provider
    app.state.request_count = 0

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "model": MODEL_NAME,
            "dimension": provider.dimension,
            "version": provider.version,
            "requests": app.state.request_count,
        }

    @app.post("/v1/embeddings")
    async def embeddings(request: Request, authorization: str | None = Header(default=None)):
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if not token:
            raise HTTPException(
                status_code=401, detail="non-empty bearer key required (dummy gate)"
            )
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid JSON body") from exc
        inputs = body.get("input") if isinstance(body, dict) else None
        if isinstance(inputs, str):
            inputs = [inputs]
        if (
            not isinstance(inputs, list)
            or not inputs
            or not all(isinstance(x, str) for x in inputs)
        ):
            raise HTTPException(
                status_code=400, detail="input must be a non-empty string or list of strings"
            )
        vectors = provider.embed_many(inputs)
        app.state.request_count += 1
        print(f"EMBEDDINGS_REQUEST count={app.state.request_count} n={len(inputs)}", flush=True)
        return JSONResponse(
            {
                "object": "list",
                "model": body.get("model", MODEL_NAME),
                "data": [
                    {"object": "embedding", "index": i, "embedding": [float(v) for v in vec]}
                    for i, vec in enumerate(vectors)
                ],
                "usage": {"prompt_tokens": 0, "total_tokens": 0},
            }
        )

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18191)
    args = parser.parse_args()
    if args.host != "127.0.0.1":
        parser.error("loopback only: --host must be 127.0.0.1")
    import uvicorn

    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
