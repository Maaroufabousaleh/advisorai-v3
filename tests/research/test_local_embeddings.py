"""LocalEmbeddingProvider: fail-closed offline, deterministic when cached."""

from __future__ import annotations

import math
import sys

import pytest

from advisorai.memory import Embedder, HashingEmbedder, MemoryLayer, MemoryRecord, MemoryStore
from advisorai.research.local_embeddings import (
    LocalEmbeddingProvider,
    ModelUnavailableError,
    _resolve_snapshot,
)


def _cached_snapshot_exists() -> bool:
    try:
        _resolve_snapshot("BAAI/bge-small-en-v1.5", None)
    except ModelUnavailableError:
        return False
    return True


CACHED = pytest.mark.skipif(
    not _cached_snapshot_exists(),
    reason="BAAI/bge-small-en-v1.5 weights not in the shared HF cache",
)


def test_hashing_embedder_satisfies_embedder_port() -> None:
    assert isinstance(HashingEmbedder(dimension=32), Embedder)


def test_missing_weights_fail_closed_without_download() -> None:
    with pytest.raises(ModelUnavailableError, match="not in the HF cache"):
        LocalEmbeddingProvider(model_id="BAAI/does-not-exist-local-embed-test")


@CACHED
def test_missing_runtime_fails_closed_on_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = LocalEmbeddingProvider()
    monkeypatch.setitem(sys.modules, "transformers", None)
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(ModelUnavailableError, match="runtime unavailable"):
        provider.load()


@CACHED
def test_local_provider_deterministic_normalized_vectors() -> None:
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    provider = LocalEmbeddingProvider()
    assert isinstance(provider, Embedder)
    assert provider.dimension == 384
    assert provider.pooling == "auto"
    assert provider.version == "local:BAAI/bge-small-en-v1.5:cls"

    texts = [
        "BTC volatility spiked after the ETF decision.",
        "Quarterly earnings missed consensus.",
        "BTC volatility spiked after the ETF decision.",
    ]
    vectors = provider.embed_many(texts)
    assert len(vectors) == 3
    for vector in vectors:
        assert len(vector) == provider.dimension
        assert all(math.isfinite(value) for value in vector)
        norm = math.sqrt(sum(value * value for value in vector))
        assert norm == pytest.approx(1.0, abs=1e-5)
    # Deterministic across calls (tiny drift tolerance for CPU kernels).
    repeat = provider.embed(texts[0])
    assert provider.similarity(vectors[0], repeat) == pytest.approx(1.0, abs=1e-5)
    assert provider.similarity(vectors[0], vectors[2]) == pytest.approx(1.0, abs=1e-5)
    assert provider.similarity(vectors[0], vectors[1]) < 0.999
    with pytest.raises(ValueError, match="blank"):
        provider.embed("  ")
    with pytest.raises(ValueError, match="dimension"):
        provider.similarity((1.0,), (1.0,))


@CACHED
def test_local_provider_drives_memory_semantic_search(tmp_path) -> None:
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    store = MemoryStore(tmp_path / "memory.sqlite")
    wanted = MemoryRecord(
        layer=MemoryLayer.SEMANTIC, title="vol", body="BTC market volatility spiked"
    )
    store.append(wanted)
    store.append(
        MemoryRecord(
            layer=MemoryLayer.SEMANTIC, title="acct", body="quarterly revenue filing"
        )
    )
    hits = store.semantic_search(
        "BTC volatility", embedder=LocalEmbeddingProvider()
    )
    assert hits[0].record.record_id == wanted.record_id
