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


def derive_data_provenance(snapshot_root: Path) -> tuple[str, str]:
    """Label snapshot data from its own manifest, never by assumption.

    A snapshot declaring synthetic generation is ``SYNTHETIC_FROZEN_FIXTURE``;
    a manifest with a declared source/data_class passes that declaration
    through (a real qualified snapshot is never mislabeled synthetic);
    anything without usable provenance is ``UNKNOWN_PROVENANCE``.
    """
    manifest_path = snapshot_root / "manifest.json"
    declared_source = ""
    declared_class = ""
    generator = ""
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
        if isinstance(manifest, dict):
            declared_source = str(manifest.get("source", ""))
            declared_class = str(manifest.get("data_class", manifest.get("provenance", "")))
            generator = str(manifest.get("generator", ""))
    blob = f"{declared_source} {declared_class} {generator}".lower()
    if "synthetic" in blob or snapshot_root.name == "synthetic-daily-2015-2025-v1":
        label = generator or declared_source or snapshot_root.name
        return (
            "SYNTHETIC_FROZEN_FIXTURE",
            f"manifest-declared synthetic fixture: {label}; not market evidence",
        )
    if declared_class.strip():
        return (
            "MANIFEST_DECLARED",
            f"manifest data_class={declared_class.strip()} source={declared_source or 'undeclared'}",
        )
    if declared_source.strip():
        return (
            "MANIFEST_DECLARED",
            f"manifest source={declared_source.strip()}; provenance as declared by snapshot",
        )
    return (
        "UNKNOWN_PROVENANCE",
        "no usable manifest provenance in snapshot; data origin unverified",
    )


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
    data_class, data_label = derive_data_provenance(snapshot_root)
    evidence: dict[str, Any] = {
        "schema_version": MODEL_FABRIC_VERSION,
        "phase": "I4",
        "data_class": data_class,
        "data_label": data_label,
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


CHRONOS_REPOSITORY_ID = "autogluon/chronos-2-small"
CHRONOS_REVISION = "ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a"
CHRONOS_HF_CACHE_DIR = "models--autogluon--chronos-2-small"


def _default_hf_cache_root() -> Path:
    import os

    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def chronos_snapshot_dir(hf_cache_root: Path | None = None) -> Path | None:
    """Local snapshot dir for the pinned Chronos revision, if cached."""
    root = (hf_cache_root or _default_hf_cache_root()) / CHRONOS_HF_CACHE_DIR / "snapshots"
    candidate = root / CHRONOS_REVISION
    return candidate if (candidate / "model.safetensors").is_file() else None


def _chronos_pipeline_class() -> tuple[str, Any] | None:
    """(origin, class) for Chronos2: transformers first, chronos package second."""
    try:
        import transformers

        cls = getattr(transformers, "Chronos2Pipeline", None)
        if cls is not None:
            return (f"transformers=={transformers.__version__}", cls)
    except Exception:
        pass
    try:
        import chronos

        cls = getattr(chronos, "Chronos2Pipeline", None)
        if cls is not None:
            version = getattr(chronos, "__version__", "unknown")
            return (f"chronos-forecasting=={version}", cls)
    except Exception:
        return None
    return None


def chronos_available(hf_cache_root: Path | None = None) -> bool:
    """True only with torch, a Chronos pipeline class, and cached weights."""
    if chronos_snapshot_dir(hf_cache_root) is None or not _package_present("torch"):
        return False
    return _chronos_pipeline_class() is not None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_chronos_evidence(
    *,
    snapshot_root: Path,
    symbol: str = "SPY",
    hf_cache_root: Path | None = None,
    context_bars: int = 512,
    horizon: int = 21,
    device: str = "cpu",
) -> dict[str, Any]:
    """One real Chronos-2-small forward pass on frozen bars vs naive baseline.

    Past-only: context ends at the cutoff bar; the realized next ``horizon``
    closes are read only for scoring. Median path comes from the model's
    quantile forecast when available. Loads weights ``local_files_only``
    from the shared HF cache; raises ``ModelUnavailable`` (quarantine)
    when the checkpoint, torch, or pipeline class is absent.
    """
    snapshot_dir = chronos_snapshot_dir(hf_cache_root)
    if snapshot_dir is None:
        raise ModelUnavailable(
            f"chronos-2-small weights for {CHRONOS_REVISION} absent from HF cache"
        )
    if not _package_present("torch"):
        raise ModelUnavailable("torch dependency unavailable for Chronos inference")
    import torch

    resolved = _chronos_pipeline_class()
    if resolved is None:
        raise ModelUnavailable("no Chronos2Pipeline in transformers or chronos-forecasting")
    pipeline_origin, pipeline_cls = resolved

    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    if symbol not in bars:
        raise ModelUnavailable(f"snapshot lacks symbol {symbol}")
    closes = [float(bar["adj_close"]) for bar in bars[symbol]]
    if len(closes) < context_bars + horizon + 1:
        raise ModelUnavailable("frozen bars too short for Chronos context+horizon")
    cutoff = len(closes) - horizon - 1
    context = closes[cutoff - context_bars + 1 : cutoff + 1]
    realized = closes[cutoff + 1 : cutoff + 1 + horizon]
    cutoff_close = closes[cutoff]

    weights_path = snapshot_dir / "model.safetensors"
    started = time.perf_counter()
    # Avoid device_map on CPU: transformers then requires accelerate even
    # for "cpu". Load plainly and move explicitly when needed.
    pipeline = None
    load_errors: list[str] = []
    for extra in (
        {"dtype": torch.float32},
        {"torch_dtype": torch.float32},
        {},
    ):
        try:
            pipeline = pipeline_cls.from_pretrained(
                str(snapshot_dir), local_files_only=True, **extra
            )
            break
        except TypeError as exc:
            load_errors.append(str(exc))
    if pipeline is None:
        raise ModelUnavailable(f"Chronos pipeline failed to load from local cache: {load_errors}")
    if device != "cpu" and hasattr(pipeline, "to"):
        pipeline = pipeline.to(device)  # type: ignore[attr-defined]
    torch.manual_seed(20261114)
    # chronos-forecasting Chronos2 wants (n_series, n_variates, history);
    # transformers variants accept 2-D. Shape follows the resolved origin.
    if pipeline_origin.startswith("chronos-forecasting"):
        context_tensor = torch.tensor([context], dtype=torch.float32).unsqueeze(1)
    else:
        context_tensor = torch.tensor([context], dtype=torch.float32)
    if hasattr(pipeline, "predict_quantiles"):
        try:
            quantiles_out = pipeline.predict_quantiles(
                context_tensor, prediction_length=horizon, quantile_levels=[0.5]
            )
        except TypeError:
            quantiles_out = pipeline.predict_quantiles(context_tensor, prediction_length=horizon)
        # chronos-forecasting returns (quantiles, mean) as per-series lists;
        # each quantile tensor is [n_variates, horizon, n_quantiles]. With
        # quantile_levels=[0.5] requested, index 0 along the last axis is the
        # median. A bare tensor is assumed [batch, horizon, quantiles] in
        # config order (0.5 at index 6).
        if isinstance(quantiles_out, tuple):
            first = quantiles_out[0][0]
            median_t = first[0, :, 0] if first.ndim == 3 else first[:, 0]
        else:
            median_t = quantiles_out[0, :, 6]
        median = [float(v) for v in median_t.tolist()]
        method = "predict_quantiles-median"
    else:
        samples = pipeline.predict(context_tensor, prediction_length=horizon)
        sample_t = samples[0] if isinstance(samples, (list, tuple)) else samples
        median = sample_t.median(dim=0).values.tolist()
        method = "predict-median-of-samples"
    latency_s = round(time.perf_counter() - started, 3)
    del pipeline

    def mae_bps(pred: Sequence[float]) -> float:
        return (
            sum(abs(p - r) for p, r in zip(pred, realized, strict=True))
            / len(realized)
            / cutoff_close
            * 10_000
        )

    naive = [cutoff_close] * horizon
    data_class, data_label = derive_data_provenance(snapshot_root)
    evidence: dict[str, Any] = {
        "schema_version": "advisorai.research.i4-chronos.v1",
        "phase": "I4",
        "candidate": "chronos-2-small",
        "repository_id": CHRONOS_REPOSITORY_ID,
        "revision": CHRONOS_REVISION,
        "data_class": data_class,
        "data_label": data_label,
        "snapshot_hash": snapshot_hash,
        "pipeline": f"{pipeline_origin}:{pipeline_cls.__name__}",
        "pipeline_method": method,
        "torch_version": torch.__version__,
        "device": device,
        "weights_path": str(weights_path),
        "weights_bytes": weights_path.stat().st_size,
        "weights_sha256": _sha256_file(weights_path),
        "symbol": symbol,
        "cutoff_index": cutoff,
        "context_bars": context_bars,
        "horizon": horizon,
        "cutoff_close": cutoff_close,
        "chronos_median": [round(float(v), 6) for v in median],
        "realized": realized,
        "mae_bps": mae_bps(median),
        "naive_mae_bps": mae_bps(naive),
        "chronos_horizon_return_bps": (median[-1] / cutoff_close - 1.0) * 10_000,
        "realized_horizon_return_bps": (realized[-1] / cutoff_close - 1.0) * 10_000,
        "latency_seconds": latency_s,
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "peak_vram_mib": 0 if device == "cpu" else None,
        "promotion": "NONE — shadow evidence only; no promotion or silent replacement",
    }
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return evidence


TTM_REPOSITORY_ID = "ibm-granite/granite-timeseries-ttm-r2"
TTM_REVISION = "d6a79570cac0f33d526601cd3a0fc7c80a8f9a2f"
TTM_HF_CACHE_DIR = "models--ibm-granite--granite-timeseries-ttm-r2"


def ttm_snapshot_dir(hf_cache_root: Path | None = None) -> Path | None:
    """Local snapshot dir for the pinned TTM-R2 revision, if cached."""
    root = (hf_cache_root or _default_hf_cache_root()) / TTM_HF_CACHE_DIR / "snapshots"
    candidate = root / TTM_REVISION
    return candidate if (candidate / "model.safetensors").is_file() else None


def _ttm_model_class() -> Any | None:
    """TinyTimeMixerForPrediction from tsfm_public, or None when unavailable."""
    try:
        from tsfm_public.models.tinytimemixer.modeling_tinytimemixer import (
            TinyTimeMixerForPrediction,
        )

        return TinyTimeMixerForPrediction
    except Exception:
        return None


def ttm_available(hf_cache_root: Path | None = None) -> bool:
    """True only with torch, tsfm_public TTM class, and cached weights."""
    if ttm_snapshot_dir(hf_cache_root) is None or not _package_present("torch"):
        return False
    return _ttm_model_class() is not None


def run_ttm_evidence(
    *,
    snapshot_root: Path,
    symbol: str = "SPY",
    hf_cache_root: Path | None = None,
    context_bars: int = 512,
    horizon: int = 21,
    device: str = "cpu",
) -> dict[str, Any]:
    """One real TTM-R2 forward pass on frozen bars vs the naive baseline.

    Past-only, same window convention as the Chronos evidence: context ends
    at the cutoff bar, realized next ``horizon`` closes are scoring-only.
    TTM-R2's native prediction length is 96; the first ``horizon`` steps
    are scored. Loads weights ``local_files_only`` from the shared HF cache;
    raises ``ModelUnavailable`` when checkpoint/torch/tsfm_public is absent.
    """
    snapshot_dir = ttm_snapshot_dir(hf_cache_root)
    if snapshot_dir is None:
        raise ModelUnavailable(f"ttm-r2 weights for {TTM_REVISION} absent from HF cache")
    if not _package_present("torch"):
        raise ModelUnavailable("torch dependency unavailable for TTM inference")
    model_cls = _ttm_model_class()
    if model_cls is None:
        raise ModelUnavailable("tsfm_public TinyTimeMixerForPrediction unavailable")
    import importlib.metadata

    import torch
    from tsfm_public.models.tinytimemixer.configuration_tinytimemixer import (
        TinyTimeMixerConfig,
    )

    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    if symbol not in bars:
        raise ModelUnavailable(f"snapshot lacks symbol {symbol}")
    closes = [float(bar["adj_close"]) for bar in bars[symbol]]
    if len(closes) < context_bars + horizon + 1:
        raise ModelUnavailable("frozen bars too short for TTM context+horizon")
    cutoff = len(closes) - horizon - 1
    context = closes[cutoff - context_bars + 1 : cutoff + 1]
    realized = closes[cutoff + 1 : cutoff + 1 + horizon]
    cutoff_close = closes[cutoff]

    weights_path = snapshot_dir / "model.safetensors"
    started = time.perf_counter()
    config = TinyTimeMixerConfig.from_pretrained(str(snapshot_dir), local_files_only=True)
    model = model_cls.from_pretrained(str(snapshot_dir), config=config, local_files_only=True)
    model.eval()
    if device != "cpu" and hasattr(model, "to"):
        model = model.to(device)
    with torch.no_grad():
        past = torch.tensor(context, dtype=torch.float32).reshape(1, context_bars, 1)
        if device != "cpu":
            past = past.to(device)
        output = model(past_values=past, return_loss=False)
    latency_s = round(time.perf_counter() - started, 3)
    native_horizon = int(config.prediction_length)
    preds = output.prediction_outputs
    if preds is None:
        preds = output.loc
    if preds is None:
        raise ModelUnavailable("TTM forward pass returned no point forecast")
    flat = preds.detach().cpu().reshape(-1).tolist()
    forecast = [float(v) for v in flat[:horizon]]
    del model

    def mae_bps(pred: Sequence[float]) -> float:
        return (
            sum(abs(p - r) for p, r in zip(pred, realized, strict=True))
            / len(realized)
            / cutoff_close
            * 10_000
        )

    naive = [cutoff_close] * horizon
    data_class, data_label = derive_data_provenance(snapshot_root)
    evidence: dict[str, Any] = {
        "schema_version": "advisorai.research.i4-ttm.v1",
        "phase": "I4",
        "candidate": "ttm-r2",
        "repository_id": TTM_REPOSITORY_ID,
        "revision": TTM_REVISION,
        "data_class": data_class,
        "data_label": data_label,
        "snapshot_hash": snapshot_hash,
        "pipeline": "tsfm_public.TinyTimeMixerForPrediction",
        "granite_tsfm_version": importlib.metadata.version("granite-tsfm"),
        "torch_version": torch.__version__,
        "device": device,
        "weights_path": str(weights_path),
        "weights_bytes": weights_path.stat().st_size,
        "weights_sha256": _sha256_file(weights_path),
        "symbol": symbol,
        "cutoff_index": cutoff,
        "context_bars": context_bars,
        "horizon": horizon,
        "native_prediction_length": native_horizon,
        "cutoff_close": cutoff_close,
        "ttm_forecast": [round(float(v), 6) for v in forecast],
        "realized": realized,
        "mae_bps": mae_bps(forecast),
        "naive_mae_bps": mae_bps(naive),
        "ttm_horizon_return_bps": (forecast[-1] / cutoff_close - 1.0) * 10_000,
        "realized_horizon_return_bps": (realized[-1] / cutoff_close - 1.0) * 10_000,
        "latency_seconds": latency_s,
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "peak_vram_mib": 0 if device == "cpu" else None,
        "promotion": "NONE — shadow evidence only; no promotion or silent replacement",
    }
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
    "CHRONOS_REPOSITORY_ID",
    "CHRONOS_REVISION",
    "MODEL_FABRIC_VERSION",
    "REGISTRY_METADATA_DATE",
    "TTM_REPOSITORY_ID",
    "TTM_REVISION",
    "WEIGHT_CANDIDATES",
    "chronos_available",
    "chronos_snapshot_dir",
    "derive_data_provenance",
    "quarantined_when_dependency_missing",
    "run_chronos_evidence",
    "run_lightgbm_evidence",
    "run_ttm_evidence",
    "ttm_available",
    "ttm_snapshot_dir",
    "verify_weight_availability",
]
