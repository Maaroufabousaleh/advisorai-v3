"""Fail-closed checkpoint tensor-match verification (offline, synthetic).

Proves the #320 silent-random-weights mode is impossible for the shared
helper in ``advisorai.research.modelfabric`` (used by the TTM/Kronos/Chronos
production loaders there) and its standalone copy in
``scripts/runtime_qualification_worker.py``:

- checkpoint/model key overlap is computed exactly;
- zero overlap always raises, even when head-mismatch prefixes are allowed;
- any missing/unexpected key outside explicitly configured allowed
  prefixes raises a typed error listing the counts;
- safetensors tensor names are read header-only from synthetic files;
- TTM class selection follows the checkpoint ``decompose`` flag.

No torch, no downloads: tiny synthetic state dicts and safetensors headers.
"""

from __future__ import annotations

import importlib.util
import json
import struct
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from advisorai.models.forecasting import ModelUnavailable
from advisorai.research.modelfabric import (
    CheckpointMismatchError,
    compute_checkpoint_overlap,
    require_checkpoint_match,
    safetensors_checkpoint_keys,
    ttm_model_class_name,
    verify_loaded_checkpoint,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _worker_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "runtime_qualification_worker_under_test",
        REPO_ROOT / "scripts" / "runtime_qualification_worker.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_safetensors(path: Path, keys: Iterable[str]) -> Path:
    header = {
        "__metadata__": {"format": "pt"},
        **{k: {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]} for k in keys},
    }
    raw = json.dumps(header).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(raw)) + raw + b"\x00\x00\x80\x3f")
    return path


class _FakeModel:
    """Minimal nn.Module stand-in: only state_dict() keys are consulted."""

    def __init__(self, keys: Iterable[str]) -> None:
        self._state = {k: object() for k in keys}

    def state_dict(self) -> dict[str, object]:
        return dict(self._state)


# ---------------------------------------------------------------------------
# Overlap computation
# ---------------------------------------------------------------------------


def test_overlap_exact_partial_and_disjoint() -> None:
    exact = compute_checkpoint_overlap(["a", "b"], ["b", "a"])
    assert exact.matched_keys == ("a", "b")
    assert exact.missing_keys == () and exact.unexpected_keys == ()
    assert exact.as_dict()["matched_key_count"] == 2

    partial = compute_checkpoint_overlap(["a", "b", "c"], ["a", "d"])
    assert partial.matched_keys == ("a",)
    assert partial.missing_keys == ("d",)
    assert partial.unexpected_keys == ("b", "c")

    # The #320 shape: plain-class state dict vs decomposed checkpoint keys.
    disjoint = compute_checkpoint_overlap(
        ["residual_forecaster.backbone.w"], ["backbone.w"]
    )
    assert disjoint.matched_count == 0
    assert disjoint.missing_count == 1 and disjoint.unexpected_count == 1


# ---------------------------------------------------------------------------
# require_checkpoint_match
# ---------------------------------------------------------------------------


def test_exact_match_passes() -> None:
    overlap = compute_checkpoint_overlap(["a", "b"], ["a", "b"])
    assert require_checkpoint_match(overlap, context="ttm") is overlap


def test_zero_match_always_fails_with_counts() -> None:
    overlap = compute_checkpoint_overlap(["x.w"], ["y.w"])
    with pytest.raises(CheckpointMismatchError) as excinfo:
        require_checkpoint_match(overlap, context="ttm")
    assert isinstance(excinfo.value, ModelUnavailable)  # quarantine-compatible
    message = str(excinfo.value)
    assert "ttm" in message
    assert "matched=0" in message and "missing=1" in message and "unexpected=1" in message


def test_zero_match_fails_even_when_all_keys_under_allowed_prefixes() -> None:
    overlap = compute_checkpoint_overlap(["head.old"], ["head.new"])
    with pytest.raises(CheckpointMismatchError):
        require_checkpoint_match(
            overlap,
            allowed_missing_prefixes=("head.",),
            allowed_unexpected_prefixes=("head.",),
        )


@pytest.mark.parametrize(
    ("checkpoint_keys", "model_keys"),
    [
        (["a"], ["a", "extra.w"]),  # missing only
        (["a", "extra.w"], ["a"]),  # unexpected only
        ([], ["a"]),  # empty checkpoint
        (["a"], []),  # empty model
        ([], []),  # both empty: nothing verified
    ],
)
def test_any_mismatch_fails_closed(checkpoint_keys: list[str], model_keys: list[str]) -> None:
    overlap = compute_checkpoint_overlap(checkpoint_keys, model_keys)
    with pytest.raises(CheckpointMismatchError):
        require_checkpoint_match(overlap)


def test_documented_head_mismatch_allowed_only_when_configured() -> None:
    overlap = compute_checkpoint_overlap(
        ["backbone.w", "head.old.w"], ["backbone.w", "head.new.w"]
    )
    with pytest.raises(CheckpointMismatchError):
        require_checkpoint_match(overlap)
    # Explicitly configured head prefixes (prediction_length override) pass.
    require_checkpoint_match(
        overlap,
        allowed_missing_prefixes=("head.new.",),
        allowed_unexpected_prefixes=("head.old.",),
    )


def test_mismatch_outside_allowed_prefix_still_fails() -> None:
    overlap = compute_checkpoint_overlap(
        ["backbone.w", "backbone.gone", "head.old.w"],
        ["backbone.w", "head.new.w"],
    )
    with pytest.raises(CheckpointMismatchError) as excinfo:
        require_checkpoint_match(
            overlap,
            allowed_missing_prefixes=("head.new.",),
            allowed_unexpected_prefixes=("head.old.",),
        )
    assert "unexpected=2" in str(excinfo.value) and "backbone.gone" in str(excinfo.value)


def test_expected_prefix_scopes_the_requirement() -> None:
    overlap = compute_checkpoint_overlap(["enc.a", "other.x"], ["enc.a", "other.y"])
    with pytest.raises(CheckpointMismatchError):
        require_checkpoint_match(overlap)
    require_checkpoint_match(overlap, expected_prefix="enc.")
    with pytest.raises(CheckpointMismatchError):  # empty scope = zero match
        require_checkpoint_match(overlap, expected_prefix="nope.")


# ---------------------------------------------------------------------------
# safetensors header keys
# ---------------------------------------------------------------------------


def test_safetensors_keys_from_file_and_directory(tmp_path: Path) -> None:
    single = _write_safetensors(tmp_path / "model.safetensors", ["a.w", "b.w"])
    assert safetensors_checkpoint_keys(single) == {"a.w", "b.w"}

    shard_dir = tmp_path / "ckpt"
    _write_safetensors(shard_dir / "model-00001-of-00002.safetensors", ["a.w"])
    _write_safetensors(shard_dir / "model-00002-of-00002.safetensors", ["b.w"])
    assert safetensors_checkpoint_keys(shard_dir) == {"a.w", "b.w"}
    assert "__metadata__" not in safetensors_checkpoint_keys(shard_dir)


def test_safetensors_keys_fail_closed_on_missing_or_malformed(tmp_path: Path) -> None:
    with pytest.raises(CheckpointMismatchError):
        safetensors_checkpoint_keys(tmp_path / "absent")
    bad = tmp_path / "model.safetensors"
    bad.write_bytes(struct.pack("<Q", 4) + b"nope")
    with pytest.raises(CheckpointMismatchError):
        safetensors_checkpoint_keys(bad)


# ---------------------------------------------------------------------------
# verify_loaded_checkpoint (fake models, synthetic checkpoints)
# ---------------------------------------------------------------------------


def test_verify_loaded_checkpoint_exact_and_wrong_class(tmp_path: Path) -> None:
    ckpt_dir = tmp_path / "snap"
    _write_safetensors(ckpt_dir / "model.safetensors", ["backbone.w", "head.w"])

    summary = verify_loaded_checkpoint(_FakeModel(["head.w", "backbone.w"]), ckpt_dir)
    assert summary["matched_key_count"] == 2
    assert summary["missing_key_count"] == 0 and summary["unexpected_key_count"] == 0
    assert summary["checkpoint_key_count"] == 2 and summary["model_key_count"] == 2

    # Wrong-class load (#320): disjoint key sets must never verify.
    with pytest.raises(CheckpointMismatchError) as excinfo:
        verify_loaded_checkpoint(_FakeModel(["plain.w"]), ckpt_dir, context="ttm")
    assert "matched=0" in str(excinfo.value)


def test_verify_loaded_checkpoint_accepts_explicit_keys_and_rejects_stateless() -> None:
    summary = verify_loaded_checkpoint(_FakeModel(["a.w"]), ["a.w"])
    assert summary["matched_key_count"] == 1
    with pytest.raises(CheckpointMismatchError):
        verify_loaded_checkpoint(object(), ["a.w"])


# ---------------------------------------------------------------------------
# TTM class selection from checkpoint config
# ---------------------------------------------------------------------------


def test_ttm_class_name_follows_decompose_flag() -> None:
    assert ttm_model_class_name({"decompose": True}) == "TinyTimeMixerForDecomposedPrediction"
    assert ttm_model_class_name({"decompose": False}) == "TinyTimeMixerForPrediction"
    assert ttm_model_class_name({}) == "TinyTimeMixerForPrediction"
    assert ttm_model_class_name({"decompose": "true"}) == "TinyTimeMixerForPrediction"


# ---------------------------------------------------------------------------
# Standalone worker copy (same semantics, no advisorai imports)
# ---------------------------------------------------------------------------


def test_worker_checkpoint_match_and_decompose_read(tmp_path: Path) -> None:
    worker = _worker_module()
    ckpt_dir = tmp_path / "model"
    _write_safetensors(ckpt_dir / "model.safetensors", ["residual_forecaster.w"])
    (ckpt_dir / "config.json").write_text(json.dumps({"decompose": True}), encoding="utf-8")

    assert worker._safetensors_keys(ckpt_dir) == {"residual_forecaster.w"}
    assert worker._checkpoint_decompose(ckpt_dir) is True
    counts = worker._require_checkpoint_match(
        _FakeModel(["residual_forecaster.w"]), ckpt_dir, context="ttm-r3"
    )
    assert counts == {"missing": 0, "unexpected": 0, "mismatched": 0}

    with pytest.raises(ValueError, match=r"matched=0 missing=1 unexpected=1"):
        worker._require_checkpoint_match(_FakeModel(["plain.w"]), ckpt_dir, context="ttm-r3")

    (ckpt_dir / "config.json").write_text(json.dumps({"decompose": False}), encoding="utf-8")
    assert worker._checkpoint_decompose(ckpt_dir) is False
