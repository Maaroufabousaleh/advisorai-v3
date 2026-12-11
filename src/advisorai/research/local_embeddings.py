"""Local, zero-API-cost embedding provider over the shared ``Embedder`` port.

Wraps a cached Hugging Face encoder (default ``BAAI/bge-small-en-v1.5``,
MIT, CLS pooling per its ``1_Pooling`` config) using ``transformers``
``AutoModel`` — no sentence-transformers dependency and no network access:
weights must already be in the shared HF cache (``local_files_only``) or
construction fails closed with :class:`ModelUnavailableError`. Vectors are
L2-normalized retrieval candidates only, never an authority source; this
provider does not replace the FTS5-first default in
``advisorai.research.retrieval`` or ``HashingEmbedder``.
"""

from __future__ import annotations

import json
import math
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Pooling = Literal["auto", "cls", "mean"]

DEFAULT_MODEL_ID = "BAAI/bge-small-en-v1.5"


class ModelUnavailableError(RuntimeError):
    """Local weights or the transformers/torch runtime are not available."""


def _hf_cache_root() -> Path:
    override = os.environ.get("HF_HOME") or os.environ.get("HF_HUB_CACHE")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".cache" / "huggingface" / "hub"


def _resolve_snapshot(model_id: str, revision: str | None) -> Path:
    """Return the cached snapshot dir, failing closed without any download."""
    # Fast path: a properly referenced cache resolves via huggingface_hub.
    try:
        from huggingface_hub import snapshot_download

        return Path(
            snapshot_download(
                model_id, revision=revision, local_files_only=True
            )
        )
    except Exception:  # noqa: BLE001 - fall through to the raw cache scan
        pass
    # Some caches were populated by snapshot path with no refs/main entry;
    # scan the shared cache directly (still offline, still fail-closed).
    repo_dir = _hf_cache_root() / f"models--{model_id.replace('/', '--')}"
    snapshots = repo_dir / "snapshots"
    candidates: list[Path] = []
    if snapshots.is_dir():
        if revision:
            pinned = snapshots / revision
            candidates = [pinned] if pinned.is_dir() else []
        else:
            candidates = sorted(
                (p for p in snapshots.iterdir() if p.is_dir()),
                key=lambda p: p.stat().st_mtime,
            )
    for candidate in candidates[-1:]:
        if (candidate / "config.json").is_file() and (
            candidate / "model.safetensors"
        ).is_file():
            return candidate
    raise ModelUnavailableError(
        f"local embedding weights for {model_id!r} are not in the HF cache "
        f"({_hf_cache_root()}); download them once explicitly, e.g. "
        f"huggingface-cli download {model_id}"
    )


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ModelUnavailableError(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ModelUnavailableError(f"{path} does not contain a JSON object")
    return value


@dataclass(slots=True)
class LocalEmbeddingProvider:
    """CPU encoder behind the ``Embedder`` port; loads weights lazily."""

    model_id: str = DEFAULT_MODEL_ID
    revision: str | None = None
    pooling: Pooling = "auto"
    batch_size: int = 32
    max_length: int = 512
    version: str = field(init=False)
    dimension: int = field(init=False)
    _snapshot: Path = field(init=False, repr=False)
    _resolved_pooling: str = field(init=False, repr=False)
    _model: object = field(default=None, init=False, repr=False)
    _tokenizer: object = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.pooling not in ("auto", "cls", "mean"):
            raise ValueError("pooling must be 'auto', 'cls', or 'mean'")
        if self.batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not self.model_id.strip() or "/" not in self.model_id:
            raise ValueError("model_id must be a namespaced HF repo id")
        self._snapshot = _resolve_snapshot(self.model_id, self.revision)
        config = _read_json(self._snapshot / "config.json")
        hidden = config.get("hidden_size")
        if not isinstance(hidden, int) or hidden < 1:
            raise ModelUnavailableError(
                f"{self._snapshot / 'config.json'} has no usable hidden_size"
            )
        self.dimension = hidden
        if self.pooling == "auto":
            pooling_path = self._snapshot / "1_Pooling" / "config.json"
            resolved = "mean"
            if pooling_path.is_file():
                pooling_cfg = _read_json(pooling_path)
                if pooling_cfg.get("pooling_mode_cls_token"):
                    resolved = "cls"
            self._resolved_pooling = resolved
        else:
            self._resolved_pooling = self.pooling
        rev = f"@{self.revision}" if self.revision else ""
        self.version = f"local:{self.model_id}{rev}:{self._resolved_pooling}"

    def load(self) -> None:
        """Load tokenizer+weights onto CPU; fail closed if runtime is absent."""
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            try:
                import torch
                from transformers import AutoModel, AutoTokenizer
            except ImportError as exc:
                raise ModelUnavailableError(
                    "local embedding runtime unavailable: install the "
                    "'models' extra plus torch (transformers/torch import "
                    f"failed: {exc})"
                ) from exc
            try:
                tokenizer = AutoTokenizer.from_pretrained(
                    str(self._snapshot), local_files_only=True
                )
                model = AutoModel.from_pretrained(
                    str(self._snapshot), local_files_only=True
                )
            except Exception as exc:  # noqa: BLE001 - fail closed, no fallback
                raise ModelUnavailableError(
                    f"cannot load local embedding model {self.model_id!r} "
                    f"from {self._snapshot}: {exc}"
                ) from exc
            model.eval()
            self._tokenizer = tokenizer
            self._model = model
            _ = torch  # keep linter honest about the lazy dependency

    def embed(self, text: str) -> tuple[float, ...]:
        return self.embed_many([text])[0]

    def embed_many(self, texts: list[str] | tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        if not texts:
            raise ValueError("embedding texts cannot be empty")
        for text in texts:
            if not text.strip():
                raise ValueError("embedding text cannot be blank")
        self.load()
        import torch

        model, tokenizer = self._model, self._tokenizer
        vectors: list[tuple[float, ...]] = []
        with torch.no_grad():
            for start in range(0, len(texts), self.batch_size):
                batch = list(texts[start : start + self.batch_size])
                encoded = tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                )
                hidden = model(**encoded).last_hidden_state
                if self._resolved_pooling == "cls":
                    pooled = hidden[:, 0]
                else:
                    mask = encoded["attention_mask"].unsqueeze(-1).float()
                    pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
                pooled = torch.nn.functional.normalize(pooled.float(), p=2, dim=1)
                for row in pooled.tolist():
                    if len(row) != self.dimension or not all(
                        math.isfinite(value) for value in row
                    ):
                        raise ModelUnavailableError(
                            "local embedding produced a non-finite or "
                            "wrong-dimension vector"
                        )
                    vectors.append(tuple(float(value) for value in row))
        return tuple(vectors)

    def similarity(self, left: tuple[float, ...], right: tuple[float, ...]) -> float:
        if len(left) != self.dimension or len(right) != self.dimension:
            raise ValueError("embedding dimensions do not match")
        if any(not math.isfinite(value) for value in (*left, *right)):
            raise ValueError("embedding values must be finite")
        return sum(a * b for a, b in zip(left, right, strict=True))


__all__ = [
    "DEFAULT_MODEL_ID",
    "LocalEmbeddingProvider",
    "ModelUnavailableError",
    "Pooling",
]
