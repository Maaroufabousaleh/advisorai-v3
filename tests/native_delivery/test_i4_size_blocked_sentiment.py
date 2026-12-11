"""I4 size-blocked sentiment models — real CPU inference, skip-guarded.

finsentiment-deberta-v3 and ModernFinBERT were previously recorded
BLOCKED_SIZE_BUDGET under a self-imposed 600 MB wave budget (PR #240).
Weights are downloaded once into the shared HF cache; these tests never
download and skip when the pinned snapshot or torch/transformers is absent
(the CI default). Evidence is SYNTHETIC_TEXT_FIXTURE only — no promotion.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "run_i4_size_blocked_sentiment.py"
_SPEC = importlib.util.spec_from_file_location("i4_size_blocked_sentiment", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

HF_CACHE_ROOT = Path.home() / ".cache" / "huggingface" / "hub"
_TORCH_PRESENT = importlib.util.find_spec("torch") is not None
_TRANSFORMERS_PRESENT = importlib.util.find_spec("transformers") is not None

# Pinned identities recorded at first download (2026-12-10).
EXPECTED: dict[str, dict[str, object]] = {
    "finsentiment-deberta-v3": {
        "weights_bytes": 737_722_356,
        "weights_sha256": "04102b01ce902223456df0d461c3be657ba1798b2d117623c65012adac1af5bc",
    },
    "modern-finbert": {
        "weights_bytes": 598_442_860,
        "weights_sha256": "498df8a37d2c2e6c8bb74561b7c670d8bdf37e7595c169b939d1a6825fa78dec",
    },
}


def _snapshot_present(candidate: str) -> bool:
    spec = _MODULE.CANDIDATES[candidate]
    snapshot = HF_CACHE_ROOT / spec["cache_dir"] / "snapshots" / spec["revision"]
    return (snapshot / "model.safetensors").is_file()


@pytest.mark.parametrize("candidate", sorted(EXPECTED))
def test_size_blocked_sentiment_real_cpu_inference(candidate: str) -> None:
    if not (_TORCH_PRESENT and _TRANSFORMERS_PRESENT):
        pytest.skip("torch/transformers not installed in this environment")
    if not _snapshot_present(candidate):
        pytest.skip(f"{candidate} weights absent from shared HF cache (no download in tests)")

    evidence = _MODULE.run_candidate(candidate, HF_CACHE_ROOT)

    assert evidence["candidate"] == candidate
    assert evidence["data_class"] == "SYNTHETIC_TEXT_FIXTURE"
    assert evidence["device"] == "cpu"
    # Identity is pinned: a different checkpoint must fail loudly, not drift.
    assert evidence["weights_bytes"] == EXPECTED[candidate]["weights_bytes"]
    assert evidence["weights_sha256"] == EXPECTED[candidate]["weights_sha256"]
    # Counts are internally consistent with the per-headline records.
    headlines = evidence["headlines"]
    assert evidence["n_headlines"] == len(headlines) == 12
    assert evidence["agreement_count"] == sum(1 for h in headlines if h["agreement"])
    assert evidence["agreement_original_3"] == sum(1 for h in headlines[:3] if h["agreement"])
    for headline in headlines:
        assert headline["predicted_label"] in {"positive", "negative", "neutral"}
        assert headline["agreement"] == (
            headline["predicted_label"] == headline["expected_label"]
        )
        total = sum(headline["probabilities"].values())
        assert total == pytest.approx(1.0, abs=1e-3)
    # Resource evidence is present and plausible for CPU inference.
    assert evidence["latency_seconds_total"] > 0
    assert evidence["load_seconds"] > 0
    assert evidence["peak_rss_mib"] > 0
    assert evidence["peak_vram_mib"] == 0
    # Evidence hash covers the payload (excluding the hash field itself).
    payload = {k: v for k, v in evidence.items() if k != "evidence_hash"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    assert evidence["evidence_hash"] == hashlib.sha256(canonical.encode()).hexdigest()


def test_absent_weights_fail_closed_without_download(tmp_path: Path) -> None:
    """A missing snapshot raises instead of silently downloading or faking."""
    with pytest.raises(FileNotFoundError):
        _MODULE.run_candidate("modern-finbert", tmp_path)
