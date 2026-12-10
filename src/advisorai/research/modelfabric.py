"""I4 model-fabric evidence: real LightGBM inference + local weights gap.

Runs the existing LightGBM runtime adapter
(:mod:`advisorai.research.lightgbm_runner`) on frozen bars through the typed
shadow path (:mod:`advisorai.research.shadow`), against the deterministic
buy-and-hold baseline on identical month-end windows and costs. Per-cutoff
failures surface as recorded abstentions; a missing dependency quarantines
the exposure. Nothing here promotes a model, submits orders, or silently
substitutes another model.

Weight availability for Chronos-2-small / TTM-R2 is verified locally only:
runtime dirs, the Hugging Face cache, and importable packages are probed
without downloading anything. Registry sizes below are the blob metadata
returned by ``GET https://huggingface.co/api/models/<repo>?blobs=true``
at the pinned roster revisions (fetched 2026-12-10, no weights downloaded).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import platform
import resource
import time
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from advisorai.models.forecasting import (
    LightGBMForecastAdapter,
    ModelUnavailable,
    NaiveForecaster,
)
from advisorai.research import ResearchRegistry
from advisorai.research.lightgbm_runner import build_lightgbm_adapter, lightgbm_dependency_version
from advisorai.research.replay import load_snapshot_bars
from advisorai.research.shadow import run_shadow

MODEL_FABRIC_VERSION = "advisorai.research.i4-modelfabric.v1"
REGISTRY_METADATA_DATE = "2026-12-10"
REGISTRY_METADATA_SOURCE = "huggingface.co/api/models?blobs=true (metadata only; no download)"

# Pinned roster revisions (configs/models/phase0_model_roster.json) and the
# exact registry blob sizes observed for those revisions.
WEIGHT_CANDIDATES: tuple[dict[str, Any], ...] = (
    {
        "candidate": "chronos-2-small",
        "repository_id": "autogluon/chronos-2-small",
        "revision": "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a",
        "license": "apache-2.0",
        "packages": ("chronos", "torch", "transformers"),
        "runtime_dir": "chronos-2-small",
        "hf_cache_dir": "models--autogluon--chronos-2-small",
        "registry_files": (
            ("config.json", 969),
            ("model.safetensors", 111_749_048),
        ),
    },
    {
        "candidate": "ttm-r2",
        "repository_id": "ibm-granite/granite-timeseries-ttm-r2",
        "revision": "d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f",
        "license": "apache-2.0",
        "packages": ("tsfm_public", "torch", "transformers"),
        "runtime_dir": "ttm-r2",
        "hf_cache_dir": "models--ibm-granite--granite-timeseries-ttm-r2",
        "registry_files": (
            ("config.json", 1563),
            ("generation_config.json", 69),
            ("model.safetensors", 3_240_592),
            ("training_args.bin", 4920),
        ),
    },
)


def _package_present(import_name: str) -> bool:
    try:
        return importlib.util.find_spec(import_name) is not None
    except (ImportError, ValueError):
        return False


def verify_weight_availability(
    *,
    runtime_root: Path,
    hf_cache_root: Path | None = None,
    package_probe: Callable[[str], bool] = _package_present,
) -> dict[str, Any]:
    """Probe local weight/package availability; never downloads.

    Status is ``BLOCKED_MISSING_WEIGHTS`` when no local ``model.safetensors``
    is found for the pinned revision, or ``WEIGHTS_PRESENT`` when one is.
    Presence alone is not a load/inference claim.
    """
    candidates: list[dict[str, Any]] = []
    for spec in WEIGHT_CANDIDATES:
        runtime_dir = runtime_root / str(spec["runtime_dir"])
        runtime_files = (
            sorted(p.name for p in runtime_dir.iterdir() if p.is_file())
            if runtime_dir.is_dir()
            else []
        )
        hf_dir = (hf_cache_root / str(spec["hf_cache_dir"])) if hf_cache_root else None
        hf_files: list[str] = []
        weight_paths: list[str] = []
        if hf_dir is not None and hf_dir.is_dir():
            for path in hf_dir.rglob("model.safetensors"):
                weight_paths.append(str(path))
            hf_files = sorted(
                {
                    p.name
                    for p in hf_dir.rglob("*")
                    if p.is_file() and p.name not in {"model.safetensors"}
                }
            )
        # A runtime dir holding real weights (not just requirements.in) counts.
        for name in runtime_files:
            if name == "model.safetensors":
                weight_paths.append(str(runtime_dir / name))
        candidates.append(
            {
                "candidate": spec["candidate"],
                "repository_id": spec["repository_id"],
                "revision": spec["revision"],
                "license": spec["license"],
                "status": "WEIGHTS_PRESENT" if weight_paths else "BLOCKED_MISSING_WEIGHTS",
                "download_performed": False,
                "packages": {pkg: bool(package_probe(pkg)) for pkg in spec["packages"]},
                "runtime_dir": str(runtime_dir),
                "runtime_dir_files": runtime_files,
                "hf_cache_root": str(hf_cache_root) if hf_cache_root else None,
                "hf_cache_other_files": hf_files,
                "weight_paths_found": weight_paths,
                "missing_artifacts": []
                if weight_paths
                else [
                    {
                        "file": name,
                        "registry_bytes": size,
                        "reason": "not present in runtime dir or HF cache",
                    }
                    for name, size in spec["registry_files"]
                ],
                "registry_weight_bytes": sum(
                    size for name, size in spec["registry_files"] if name == "model.safetensors"
                ),
                "registry_total_bytes": sum(size for _, size in spec["registry_files"]),
                "registry_metadata_date": REGISTRY_METADATA_DATE,
                "registry_metadata_source": REGISTRY_METADATA_SOURCE,
            }
        )
    return {
        "schema_version": "advisorai.research.i4-weight-availability.v1",
        "download_performed": False,
        "candidates": candidates,
    }


def _exposure_dict(result: Any) -> dict[str, Any]:
    return {
        "symbol": result.symbol,
        "model_name": result.model_name,
        "observations": result.observations,
        "abstentions": result.abstentions,
        "mae_bps": str(result.mae_bps),
        "directional_accuracy": str(result.directional_accuracy),
        "net_utility_bps": str(result.net_utility_bps),
        "baseline_net_bps": str(result.baseline_net_bps),
        "adds_marginal_value": result.adds_marginal_value,
        "latency_p50_ms": result.latency_p50_ms,
        "peak_ram_mib": result.peak_ram_mib,
        "quarantined": result.quarantined,
        "quarantine_reason": result.quarantine_reason,
        "experiment_id": str(result.experiment_id) if result.experiment_id else None,
    }


def run_lightgbm_evidence(
    *,
    snapshot_root: Path,
    registry_path: Path,
    symbols: Sequence[str] = ("SPY",),
    runtime_root: Path | None = None,
    hf_cache_root: Path | None = None,
) -> dict[str, Any]:
    """Real LightGBM inference on frozen bars vs deterministic baselines.

    The LightGBM path and the naive (last-value) deterministic path go through
    the same typed shadow evaluation: identical month-end windows and the
    same per-symbol cost scenario, plus the buy-and-hold baseline net utility
    recorded inside each evaluation. Early cutoffs that cannot train are
    recorded abstentions, never silent skips.
    """
    started = time.perf_counter()
    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    code_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

    def factory(symbol: str, symbol_bars: Any) -> tuple[Any, dict[str, Any]]:
        closes = tuple(bar["adj_close"] for bar in symbol_bars)
        return build_lightgbm_adapter(closes)

    registry = ResearchRegistry(registry_path)
    lgbm_report = run_shadow(
        registry=registry,
        snapshot_root=snapshot_root,
        symbols=tuple(symbols),
        model_factory=factory,
    )
    naive_report = run_shadow(
        registry=registry,
        snapshot_root=snapshot_root,
        symbols=tuple(symbols),
        model=NaiveForecaster(),
        model_identity={
            "candidate": "naive-deterministic-baseline",
            "role": "deterministic_baseline",
            "runtime_class": "advisorai-deterministic",
            "repository_id": None,
            "revision": None,
            "device": "cpu",
        },
    )

    # Determinism probe: a second adapter build must pin the same checkpoint.
    first_closes = tuple(bar["adj_close"] for bar in bars[symbols[0]])
    _, identity2 = build_lightgbm_adapter(first_closes)
    checkpoint_stable = (
        identity2["checkpoint_hash"] == lgbm_report.model_identity["checkpoint_hash"]
    )

    weights = verify_weight_availability(
        runtime_root=runtime_root or Path("model_runtimes"),
        hf_cache_root=hf_cache_root,
    )
    evidence: dict[str, Any] = {
        "schema_version": MODEL_FABRIC_VERSION,
        "phase": "I4",
        "data_class": "SYNTHETIC_FROZEN_FIXTURE",
        "data_label": (
            "synthetic-daily-2015-2025-v1 generated fixture bars; "
            "not market data and not a profitability claim"
        ),
        "snapshot_root": str(snapshot_root),
        "snapshot_hash": snapshot_hash,
        "snapshot_hash_matches_across_runs": (
            lgbm_report.snapshot_hash == naive_report.snapshot_hash == snapshot_hash
        ),
        "code_hash": code_hash,
        "promotion": "NONE — shadow evidence only; no promotion or silent replacement",
        "lightgbm": {
            "dependency": f"lightgbm=={lightgbm_dependency_version()}",
            "identity": lgbm_report.model_identity,
            "checkpoint_stable_across_rebuild": checkpoint_stable,
            "exposures": [_exposure_dict(r) for r in lgbm_report.exposures],
        },
        "deterministic_baseline": {
            "model": "naive-last-value",
            "exposures": [_exposure_dict(r) for r in naive_report.exposures],
        },
        "weights": weights,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "device": "cpu",
            "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            "elapsed_seconds": round(time.perf_counter() - started, 3),
        },
    }
    # Content hash over the evidence payload (excluding the hash field itself).
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return evidence


def quarantined_when_dependency_missing() -> bool:
    """An adapter with no pinned checkpoint/runner refuses, never falls back."""
    adapter = LightGBMForecastAdapter()
    try:
        adapter.predict((Decimal("1"), Decimal("2")), 1)
    except ModelUnavailable:
        return True
    return False


__all__ = [
    "MODEL_FABRIC_VERSION",
    "REGISTRY_METADATA_DATE",
    "WEIGHT_CANDIDATES",
    "quarantined_when_dependency_missing",
    "run_lightgbm_evidence",
    "verify_weight_availability",
]
