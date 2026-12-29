"""I4 model fabric: real LightGBM inference on frozen bars + weights gap.

Proves (with the real ``lightgbm`` package when installed):
- the existing runtime adapter trains/infers on frozen fixture bars and
  emits typed shadow evidence vs the deterministic baseline on identical
  month-end windows and costs (buy-and-hold net recorded alongside);
- per-run identity is a pinned SHA-256 checkpoint hash, stable across a
  rebuild, with dependency version recorded;
- early cutoffs that cannot train are recorded abstentions, and a missing
  checkpoint/runner quarantines instead of silently substituting;
- Chronos-2-small / TTM-R2 weight availability is verified locally with no
  download: absent weights are recorded as BLOCKED_MISSING_WEIGHTS with
  exact missing artifacts and registry sizes.

The frozen bars here are the generated SYNTHETIC fixture
(``synthetic-daily-2015-2025-v1``) -- labelled as such, never market evidence.
GPU/Kronos/FinBERT/OpenAI gateway routes remain out of scope for this slice.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

from advisorai.models.forecasting import ModelUnavailable
from advisorai.research.modelfabric import (
    _load_kronos_modules,
    chronos_available,
    chronos_snapshot_dir,
    derive_data_provenance,
    finbert_available,
    kronos_available,
    kronos_mini_available,
    quarantined_when_dependency_missing,
    run_chronos_evidence,
    run_finbert_evidence,
    run_kronos_evidence,
    run_kronos_mini_evidence,
    run_lightgbm_evidence,
    run_timesfm3_evidence,
    run_ttm_evidence,
    timesfm3_available,
    timesfm3_blocker_evidence,
    ttm_available,
    verify_weight_availability,
)
from advisorai.research.synthetic import materialize as materialize_synthetic

HAS_LIGHTGBM = importlib.util.find_spec("lightgbm") is not None
needs_lightgbm = pytest.mark.skipif(not HAS_LIGHTGBM, reason="lightgbm not installed")

REPO_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_NAME = "synthetic-daily-2015-2025-v1"


@pytest.fixture(scope="module")
def frozen_snapshot(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("i4") / SNAPSHOT_NAME
    materialize_synthetic(root)
    return root


@pytest.fixture(scope="module")
def evidence(frozen_snapshot: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    return run_lightgbm_evidence(
        snapshot_root=frozen_snapshot,
        registry_path=tmp_path_factory.mktemp("i4reg") / "registry.sqlite3",
        symbols=("SPY",),
        runtime_root=REPO_ROOT / "model_runtimes",
        hf_cache_root=None,
    )


@needs_lightgbm
def test_lightgbm_real_inference_typed_evidence_vs_baseline(evidence: dict) -> None:
    assert evidence["data_class"] == "SYNTHETIC_FROZEN_FIXTURE"
    assert evidence["promotion"].startswith("NONE")
    assert len(evidence["evidence_hash"]) == 64
    assert evidence["snapshot_hash_matches_across_runs"] is True

    lgbm_identity = evidence["lightgbm"]["identity"]
    assert lgbm_identity["candidate"] == "lightgbm"
    assert lgbm_identity["revision"] == evidence["lightgbm"]["dependency"].split("==")[1]
    assert len(lgbm_identity["checkpoint_hash"]) == 64
    assert evidence["lightgbm"]["checkpoint_stable_across_rebuild"] is True

    (lgbm,) = evidence["lightgbm"]["exposures"]
    (naive,) = evidence["deterministic_baseline"]["exposures"]
    assert lgbm["quarantined"] is False
    assert lgbm["observations"] == naive["observations"] == 120
    # Same windows/costs: both paths record the identical buy-and-hold baseline.
    assert lgbm["baseline_net_bps"] == naive["baseline_net_bps"]
    # Early cutoffs lack training rows: recorded abstentions, never silent skips.
    assert lgbm["abstentions"] >= 1
    assert naive["abstentions"] == 0
    # Model actually ran: its MAE differs from the naive repeat-last-value path.
    assert lgbm["mae_bps"] != naive["mae_bps"]
    assert lgbm["experiment_id"] and naive["experiment_id"]


@needs_lightgbm
def test_missing_checkpoint_quarantines_without_fallback() -> None:
    assert quarantined_when_dependency_missing() is True


def test_weights_gap_is_blocked_missing_without_download(tmp_path: Path) -> None:
    # Empty HF cache + the repo runtime dirs (requirements.in only).
    report = verify_weight_availability(
        runtime_root=REPO_ROOT / "model_runtimes",
        hf_cache_root=tmp_path / "empty-hf-cache",
        package_probe=lambda name: False,
    )
    assert report["download_performed"] is False
    by_candidate = {c["candidate"]: c for c in report["candidates"]}
    assert set(by_candidate) == {"chronos-2-small", "ttm-r2"}

    chronos = by_candidate["chronos-2-small"]
    assert chronos["status"] == "BLOCKED_MISSING_WEIGHTS"
    assert chronos["repository_id"] == "autogluon/chronos-2-small"
    assert chronos["revision"] == "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
    assert chronos["runtime_dir_files"] == ["requirements.in"]
    missing = {m["file"]: m["registry_bytes"] for m in chronos["missing_artifacts"]}
    assert missing["model.safetensors"] == 111_749_048
    assert chronos["registry_weight_bytes"] == 111_749_048
    assert chronos["packages"] == {"chronos": False, "torch": False, "transformers": False}

    ttm = by_candidate["ttm-r2"]
    assert ttm["status"] == "BLOCKED_MISSING_WEIGHTS"
    assert ttm["repository_id"] == "ibm-granite/granite-timeseries-ttm-r2"
    assert ttm["revision"] == "d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f"
    assert ttm["runtime_dir_files"] == ["requirements.in"]
    ttm_missing = {m["file"]: m["registry_bytes"] for m in ttm["missing_artifacts"]}
    assert ttm_missing["model.safetensors"] == 3_240_592
    assert ttm["registry_weight_bytes"] == 3_240_592


def test_weights_present_branch_needs_no_download(tmp_path: Path) -> None:
    # If a real checkpoint ever lands in the runtime dir, status flips and
    # nothing is reported missing -- without claiming a load happened.
    runtime = tmp_path / "model_runtimes"
    (runtime / "ttm-r2").mkdir(parents=True)
    (runtime / "ttm-r2" / "requirements.in").write_text("# stub\n", encoding="utf-8")
    (runtime / "ttm-r2" / "model.safetensors").write_bytes(b"stub-not-loaded")
    report = verify_weight_availability(
        runtime_root=runtime,
        hf_cache_root=tmp_path / "empty-hf-cache",
        package_probe=lambda name: False,
    )
    ttm = {c["candidate"]: c for c in report["candidates"]}["ttm-r2"]
    assert ttm["status"] == "WEIGHTS_PRESENT"
    assert ttm["missing_artifacts"] == []
    assert ttm["weight_paths_found"]


def test_provenance_label_derived_from_manifest(tmp_path: Path) -> None:
    import json

    declared = tmp_path / "qualified-feed-snapshot"
    declared.mkdir()
    (declared / "manifest.json").write_text(
        json.dumps({"source": "example-exchange-qualified-feed", "data_class": "qualified_market"}),
        encoding="utf-8",
    )
    data_class, label = derive_data_provenance(declared)
    assert data_class == "MANIFEST_DECLARED"
    assert "example-exchange-qualified-feed" in label
    assert "SYNTHETIC" not in data_class

    bare = tmp_path / "bare-snapshot"
    bare.mkdir()
    data_class, _ = derive_data_provenance(bare)
    assert data_class == "UNKNOWN_PROVENANCE"

    synth = tmp_path / SNAPSHOT_NAME
    synth.mkdir()
    (synth / "manifest.json").write_text(
        json.dumps({"source": "synthetic-deterministic-v1", "generator": "NOT market data"}),
        encoding="utf-8",
    )
    data_class, _ = derive_data_provenance(synth)
    assert data_class == "SYNTHETIC_FROZEN_FIXTURE"

    # Directory NAME alone never implies synthetic: same name, no manifest,
    # must stay UNKNOWN_PROVENANCE (manifest-first, no path-name override).
    named_only = tmp_path / "elsewhere" / SNAPSHOT_NAME
    named_only.mkdir(parents=True)
    data_class, _ = derive_data_provenance(named_only)
    assert data_class == "UNKNOWN_PROVENANCE"


@pytest.mark.skipif(
    not chronos_available(),
    reason="Chronos weights/torch/pipeline absent (CI: no HF cache download)",
)
def test_chronos_real_inference_on_frozen_bars(frozen_snapshot: Path) -> None:
    result = run_chronos_evidence(snapshot_root=frozen_snapshot, symbol="SPY")
    assert result["candidate"] == "chronos-2-small"
    assert result["revision"] == "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
    assert result["weights_bytes"] == 111_749_048
    assert len(result["weights_sha256"]) == 64
    assert len(result["chronos_median"]) == result["horizon"] == 21
    assert len(result["realized"]) == 21
    assert all(v > 0 for v in result["chronos_median"])
    assert result["cutoff_index"] + result["horizon"] < 2869
    assert result["mae_bps"] > 0 and result["naive_mae_bps"] > 0
    assert len(result["evidence_hash"]) == 64


@pytest.mark.skipif(
    not ttm_available(),
    reason="TTM weights/torch/tsfm_public absent (CI: no HF cache download)",
)
def test_ttm_real_inference_on_frozen_bars(frozen_snapshot: Path) -> None:
    result = run_ttm_evidence(snapshot_root=frozen_snapshot, symbol="SPY")
    assert result["candidate"] == "ttm-r2"
    assert result["revision"] == "d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f"
    assert result["weights_bytes"] == 3_240_592
    assert result["weights_sha256"] == (
        "a706726a7eb01bbcb42994b7dcb3c06ea9557898dbae8d480eb04fe8ccb89710"
    )
    # Same past-only window as the Chronos evidence (cutoff 2847, 512 bars).
    assert result["cutoff_index"] == 2847
    assert result["context_bars"] == 512
    assert len(result["ttm_forecast"]) == result["horizon"] == 21
    assert result["native_prediction_length"] == 96
    assert all(v > 0 for v in result["ttm_forecast"])
    assert result["mae_bps"] > 0 and result["naive_mae_bps"] > 0
    assert len(result["evidence_hash"]) == 64


KRONOS_SRC = Path(os.environ.get("KRONOS_SRC", "/tmp/kronos-src"))
_KRONOS_SRC_ARG = KRONOS_SRC if KRONOS_SRC.is_dir() else None


@pytest.mark.skipif(
    not kronos_available(kronos_src=_KRONOS_SRC_ARG),
    reason="Kronos weights/torch/upstream code absent (CI: no downloads)",
)
def test_kronos_real_inference_on_frozen_bars(frozen_snapshot: Path) -> None:
    result = run_kronos_evidence(
        snapshot_root=frozen_snapshot, symbol="SPY", kronos_src=_KRONOS_SRC_ARG
    )
    assert result["candidate"] == "kronos-small"
    assert result["license"] == "mit"
    assert result["weights_bytes"] == 98_980_656
    assert result["weights_sha256"] == (
        "b082dfcbd8e8c142a725c8bbb99781802f38fec81210e13479effb32b3c3e020"
    )
    assert result["tokenizer_weights_bytes"] == 15_842_368
    assert result["cutoff_index"] == 2847
    assert len(result["kronos_forecast_close"]) == result["horizon"] == 21
    assert all(v > 0 for v in result["kronos_forecast_close"])
    assert result["mae_bps"] > 0 and result["naive_mae_bps"] > 0
    assert len(result["evidence_hash"]) == 64


@pytest.mark.skipif(
    not kronos_mini_available(kronos_src=_KRONOS_SRC_ARG),
    reason="Kronos-mini weights/torch/upstream code absent (CI: no downloads)",
)
def test_kronos_mini_cpu_inference_on_frozen_bars(frozen_snapshot: Path) -> None:
    result = run_kronos_mini_evidence(
        snapshot_root=frozen_snapshot, symbol="SPY", kronos_src=_KRONOS_SRC_ARG
    )
    assert result["candidate"] == "kronos-mini"
    assert result["license"] == "mit"
    assert result["device"] == "cpu"
    assert result["weights_bytes"] == 16_440_776
    assert result["weights_sha256"] == (
        "a7d5f37e2e9fbd9891f7d7d4f72574512dd1f704fee14223e0a8cd0fbf54197c"
    )
    assert result["tokenizer_weights_bytes"] == 15_842_368
    # Same #240 window as Chronos/TTM/Kronos-small (cutoff 2847, 512 bars).
    assert result["cutoff_index"] == 2847
    assert result["context_bars"] == 512
    assert result["seeds"] == [20261114, 20261115, 20261116]
    assert len(result["per_seed"]) == 3
    assert len(result["kronos_forecast_close_mean"]) == result["horizon"] == 21
    assert all(len(s["forecast_close"]) == 21 for s in result["per_seed"])
    assert all(v > 0 for v in result["kronos_forecast_close_mean"])
    assert result["mae_bps_h21"] > 0 and result["mae_bps_h8"] > 0
    assert result["naive_mae_bps_h21"] == pytest.approx(107.83, abs=0.01)
    assert 0.0 <= result["directional_accuracy_h21"] <= 1.0
    assert 0.0 <= result["directional_accuracy_h8"] <= 1.0
    assert result["nonfinite_count"] == 0
    model_verify = result["checkpoint_verification"]["model"]
    assert model_verify["matched_key_count"] == model_verify["checkpoint_key_count"] > 0
    assert model_verify["missing_key_count"] == 0
    assert model_verify["unexpected_key_count"] == 0
    tokenizer_verify = result["checkpoint_verification"]["tokenizer"]
    assert tokenizer_verify["matched_key_count"] == tokenizer_verify["checkpoint_key_count"] > 0
    assert len(result["evidence_hash"]) == 64


@pytest.mark.skipif(
    not finbert_available(),
    reason="FinBERT weights/torch absent (CI: no HF cache download)",
)
def test_finbert_real_sentiment_on_synthetic_headlines() -> None:
    result = run_finbert_evidence()
    assert result["candidate"] == "finbert-minilm"
    assert result["license"] == "mit"
    assert result["data_class"] == "SYNTHETIC_TEXT_FIXTURE"
    assert result["weights_bytes"] == 133_467_916
    assert result["weights_sha256"] == (
        "6472624b108950532b978d2c4b6dab200cbeba6f54736c1e22a4b82d1e36857e"
    )
    assert result["agreement_count"] == 3
    for headline in result["headlines"]:
        assert headline["text"].startswith("Synthetic fixture headline:")
        assert headline["predicted_label"] == headline["expected_label"]
        total = sum(headline["probabilities"].values())
        assert abs(total - 1.0) < 1e-4
    assert len(result["evidence_hash"]) == 64


def test_kronos_loader_is_file_path_no_syspath_mutation(tmp_path: Path) -> None:
    import sys
    import types

    # A pre-existing unrelated top-level `model` module must neither satisfy
    # availability nor be consulted: the loader resolves by file path only.
    fake = types.ModuleType("model")
    fake.KronosPredictor = object  # wrong-module trap
    previous = sys.modules.get("model")
    sys.modules["model"] = fake
    path_before = list(sys.path)
    try:
        assert _load_kronos_modules(tmp_path / "no-such-src") is None
        assert _load_kronos_modules(None) is None
    finally:
        if previous is None:
            sys.modules.pop("model", None)
        else:
            sys.modules["model"] = previous
    assert sys.path == path_before


@pytest.mark.skipif(
    _KRONOS_SRC_ARG is None,
    reason="no local Kronos clone (KRONOS_SRC) for loader identity check",
)
def test_kronos_loader_uses_unique_module_names() -> None:
    loaded = _load_kronos_modules(_KRONOS_SRC_ARG)
    assert loaded is not None
    _, _, predictor_cls = loaded
    assert predictor_cls.__module__ == "advisorai_kronos_upstream"


@pytest.mark.skipif(
    not chronos_available(),
    reason="Chronos pipeline absent; corrupt-weights quarantine n/a",
)
def test_chronos_corrupt_weights_quarantine_as_model_unavailable(
    frozen_snapshot: Path, tmp_path: Path
) -> None:
    import shutil

    real_dir = chronos_snapshot_dir()
    assert real_dir is not None
    cache_root = tmp_path / "hf-cache"
    snapshot = (
        cache_root
        / "models--autogluon--chronos-2-small"
        / "snapshots"
        / "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
    )
    snapshot.mkdir(parents=True)
    (snapshot / "model.safetensors").write_bytes(b"not-a-real-checkpoint")
    shutil.copy(real_dir / "config.json", snapshot / "config.json")
    with pytest.raises(ModelUnavailable):
        run_chronos_evidence(snapshot_root=frozen_snapshot, hf_cache_root=cache_root)


def test_timesfm3_blocked_by_size_and_license_without_download(tmp_path: Path) -> None:
    # Deterministic against an empty cache: precise blocker, no download.
    evidence = timesfm3_blocker_evidence(hf_cache_root=tmp_path / "empty-cache")
    assert evidence["candidate"] == "timesfm3"
    assert evidence["repository_id"] == "google/timesfm-3.0-pytorch"
    assert evidence["revision"] == "297aa8f81ab7e152fa70c00de64e2da596d50572"
    assert evidence["safetensors_bytes"] == 1_322_898_824
    assert evidence["download_budget_bytes"] == 600_000_000
    assert evidence["over_budget"] is True
    assert "Non-Commercial" in evidence["license"]
    assert evidence["status"] == "BLOCKED_SIZE_BUDGET"
    assert evidence["download_performed"] is False
    assert evidence["local_checkpoint_present"] is False
    assert len(evidence["evidence_hash"]) == 64


@pytest.mark.skipif(
    not timesfm3_available(),
    reason="TimesFM3 weights/package absent (CI downloads nothing)",
)
def test_timesfm3_availability_flips_blocker_status() -> None:
    # Runs only with the pinned checkpoint cached + timesfm3 installed
    # (owner-waived research download, 2026-12-11); status flips from
    # BLOCKED_SIZE_BUDGET to the measured research-only record.
    evidence = timesfm3_blocker_evidence()
    assert evidence["local_checkpoint_present"] is True
    assert evidence["downloaded_once_shared_cache"] is True
    assert evidence["status"] == "MEASURED_RESEARCH_ONLY"


@pytest.mark.skipif(
    not timesfm3_available(),
    reason="TimesFM3 weights/package absent (CI downloads nothing)",
)
def test_timesfm3_real_inference_on_frozen_bars(frozen_snapshot: Path) -> None:
    result = run_timesfm3_evidence(snapshot_root=frozen_snapshot, symbol="SPY")
    assert result["candidate"] == "timesfm3"
    assert result["revision"] == "297aa8f81ab7e152fa70c00de64e2da596d50572"
    assert "Non-Commercial" in result["license"]
    assert result["weights_bytes"] == 1_322_898_824
    assert result["weights_sha256"] == (
        "a7592b0a8432baee54483254e5647856911ce69e09d09a9bb65904b2d98f17da"
    )
    # Same past-only window as Chronos/TTM/Kronos (cutoff 2847, 512 bars).
    assert result["cutoff_index"] == 2847
    assert result["context_bars"] == 512
    assert result["naive_mae_bps"] == pytest.approx(107.83, abs=0.01)
    assert len(result["timesfm3_forecast"]) == result["horizon"] == 21
    assert all(v > 0 for v in result["timesfm3_forecast"])
    assert result["mae_bps"] > 0
    assert result["promotion"].startswith("NONE")
    assert len(result["evidence_hash"]) == 64
