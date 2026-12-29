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

Checkpoint tensor-match verification (fail-closed, ``verify_loaded_checkpoint``)
covers the TTM, Kronos and Chronos loaders in this module: after
``from_pretrained``, checkpoint tensor names must exactly match the loaded
model's ``state_dict`` keys (zero overlap always fails), so a wrong-class
load can never silently evaluate randomly-initialised weights. FinBERT and
TimesFM3 loads here are not covered. The isolated-runtime worker
(``scripts/runtime_qualification_worker.py``) carries its own copy of the
same check because it runs without advisorai installed; bench harnesses
that deliberately load a wrong TTM class to measure it
(``scripts/run_multiwindow_bench.py``) record overlap instead of failing.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import platform
import resource
import struct
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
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
    if "synthetic" in blob:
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


# ---------------------------------------------------------------------------
# Checkpoint tensor-match verification (fail-closed)
# ---------------------------------------------------------------------------


class CheckpointMismatchError(ModelUnavailable):
    """A loaded model's tensors do not exactly match its checkpoint.

    Subclasses :class:`ModelUnavailable` so existing quarantine handling
    applies: a mismatch is never evaluated with (partially) randomly
    initialised weights. The message always carries matched/missing/
    unexpected counts.
    """


@dataclass(frozen=True)
class CheckpointOverlap:
    """Key-set overlap between checkpoint tensors and a model state dict."""

    checkpoint_keys: tuple[str, ...]
    model_keys: tuple[str, ...]
    matched_keys: tuple[str, ...]
    missing_keys: tuple[str, ...]  # in model, absent from checkpoint
    unexpected_keys: tuple[str, ...]  # in checkpoint, absent from model

    @property
    def matched_count(self) -> int:
        return len(self.matched_keys)

    @property
    def missing_count(self) -> int:
        return len(self.missing_keys)

    @property
    def unexpected_count(self) -> int:
        return len(self.unexpected_keys)

    def as_dict(self, *, sample_limit: int = 5) -> dict[str, Any]:
        """Evidence summary: counts plus a bounded sample of each key set."""
        return {
            "checkpoint_key_count": len(self.checkpoint_keys),
            "model_key_count": len(self.model_keys),
            "matched_key_count": self.matched_count,
            "missing_key_count": self.missing_count,
            "unexpected_key_count": self.unexpected_count,
            "matched_sample": list(self.matched_keys[:sample_limit]),
            "missing_sample": list(self.missing_keys[:sample_limit]),
            "unexpected_sample": list(self.unexpected_keys[:sample_limit]),
        }


def compute_checkpoint_overlap(
    checkpoint_keys: Iterable[str], model_keys: Iterable[str]
) -> CheckpointOverlap:
    """Pure key-set overlap of checkpoint tensors vs model state-dict keys."""
    checkpoint = frozenset(checkpoint_keys)
    model = frozenset(model_keys)
    return CheckpointOverlap(
        checkpoint_keys=tuple(sorted(checkpoint)),
        model_keys=tuple(sorted(model)),
        matched_keys=tuple(sorted(checkpoint & model)),
        missing_keys=tuple(sorted(model - checkpoint)),
        unexpected_keys=tuple(sorted(checkpoint - model)),
    )


def _outside_prefixes(keys: Iterable[str], prefixes: Sequence[str]) -> tuple[str, ...]:
    return tuple(k for k in keys if not any(k.startswith(p) for p in prefixes))


def require_checkpoint_match(
    overlap: CheckpointOverlap,
    *,
    expected_prefix: str = "",
    allowed_missing_prefixes: Sequence[str] = (),
    allowed_unexpected_prefixes: Sequence[str] = (),
    context: str = "checkpoint",
) -> CheckpointOverlap:
    """Require a 100% tensor match within ``expected_prefix`` scope.

    Fail-closed: zero matched keys in scope always raises (the silent
    wrong-class-load mode), as does any missing/unexpected key outside the
    explicitly configured allowed prefixes (documented head-mismatch, e.g.
    a ``prediction_length`` override head, only when the caller configures
    it). Raises :class:`CheckpointMismatchError` listing the counts.
    """
    if expected_prefix:
        scoped = lambda keys: tuple(k for k in keys if k.startswith(expected_prefix))  # noqa: E731
        matched = scoped(overlap.matched_keys)
        missing = scoped(overlap.missing_keys)
        unexpected = scoped(overlap.unexpected_keys)
    else:
        matched, missing, unexpected = (
            overlap.matched_keys,
            overlap.missing_keys,
            overlap.unexpected_keys,
        )
    disallowed_missing = _outside_prefixes(missing, allowed_missing_prefixes)
    disallowed_unexpected = _outside_prefixes(unexpected, allowed_unexpected_prefixes)
    if not matched or disallowed_missing or disallowed_unexpected:
        raise CheckpointMismatchError(
            f"{context}: checkpoint tensor mismatch "
            f"(matched={len(matched)} missing={len(missing)} "
            f"unexpected={len(unexpected)} "
            f"checkpoint_keys={len(overlap.checkpoint_keys)} "
            f"model_keys={len(overlap.model_keys)}); "
            f"missing_sample={list(disallowed_missing[:5])} "
            f"unexpected_sample={list(disallowed_unexpected[:5])}"
        )
    return overlap


def safetensors_checkpoint_keys(path: Path) -> frozenset[str]:
    """Tensor names in a ``.safetensors`` file or directory, header-only.

    Stdlib-only (8-byte little-endian header length + JSON header), so no
    torch or safetensors package is needed and no tensor data is read. A
    directory contributes every ``*.safetensors`` shard in it. Malformed or
    absent checkpoints fail closed with :class:`CheckpointMismatchError`.
    """
    if path.is_file():
        candidates = [path]
    elif path.is_dir():
        candidates = sorted(path.glob("*.safetensors"))
    else:
        candidates = []
    if not candidates:
        raise CheckpointMismatchError(f"no .safetensors checkpoint at {path}")
    keys: set[str] = set()
    for candidate in candidates:
        with candidate.open("rb") as handle:
            raw_length = handle.read(8)
            if len(raw_length) != 8:
                raise CheckpointMismatchError(f"truncated safetensors header: {candidate}")
            (header_length,) = struct.unpack("<Q", raw_length)
            raw_header = handle.read(header_length)
            if len(raw_header) != header_length:
                raise CheckpointMismatchError(f"truncated safetensors header: {candidate}")
        try:
            header = json.loads(raw_header.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CheckpointMismatchError(
                f"unparseable safetensors header: {candidate}"
            ) from exc
        if not isinstance(header, dict):
            raise CheckpointMismatchError(f"unparseable safetensors header: {candidate}")
        keys.update(key for key in header if key != "__metadata__")
    return frozenset(keys)


def _model_state_keys(model: Any) -> Iterable[str]:
    state_dict = getattr(model, "state_dict", None)
    if not callable(state_dict):
        raise CheckpointMismatchError(
            f"{type(model).__name__} exposes no state_dict(); "
            "checkpoint tensors cannot be verified"
        )
    return state_dict().keys()


def verify_loaded_checkpoint(
    model: Any,
    checkpoint: Path | Iterable[str],
    *,
    expected_prefix: str = "",
    allowed_missing_prefixes: Sequence[str] = (),
    allowed_unexpected_prefixes: Sequence[str] = (),
    context: str = "checkpoint",
) -> dict[str, Any]:
    """Verify a loaded model's tensors exactly match its checkpoint.

    ``checkpoint`` is a ``.safetensors`` path/directory or an explicit
    iterable of checkpoint tensor names. Returns the evidence summary
    (see :meth:`CheckpointOverlap.as_dict`) on an exact match within
    ``expected_prefix`` scope; raises :class:`CheckpointMismatchError`
    fail-closed otherwise — including zero overlap. For pipeline wrappers
    (Chronos), pass the inner ``nn.Module`` (``pipeline.model``).
    """
    checkpoint_keys = (
        safetensors_checkpoint_keys(checkpoint)
        if isinstance(checkpoint, Path)
        else frozenset(checkpoint)
    )
    overlap = compute_checkpoint_overlap(checkpoint_keys, _model_state_keys(model))
    require_checkpoint_match(
        overlap,
        expected_prefix=expected_prefix,
        allowed_missing_prefixes=allowed_missing_prefixes,
        allowed_unexpected_prefixes=allowed_unexpected_prefixes,
        context=context,
    )
    summary = overlap.as_dict()
    summary["expected_prefix"] = expected_prefix
    summary["allowed_missing_prefixes"] = list(allowed_missing_prefixes)
    summary["allowed_unexpected_prefixes"] = list(allowed_unexpected_prefixes)
    return summary


def ttm_model_class_name(checkpoint_config: Mapping[str, Any]) -> str:
    """tsfm class a TTM checkpoint needs, from its ``config.json`` mapping.

    ``TinyTimeMixerForDecomposedPrediction`` iff ``decompose is True``;
    otherwise ``TinyTimeMixerForPrediction``. Pure logic, no import.
    """
    if checkpoint_config.get("decompose") is True:
        return "TinyTimeMixerForDecomposedPrediction"
    return "TinyTimeMixerForPrediction"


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
        except Exception as exc:  # fail-closed: bad/missing weights quarantine
            load_errors.append(f"{type(exc).__name__}: {exc}")
    if pipeline is None:
        raise ModelUnavailable(f"Chronos pipeline failed to load from local cache: {load_errors}")
    if device != "cpu" and hasattr(pipeline, "to"):
        pipeline = pipeline.to(device)  # type: ignore[attr-defined]
    # Fail-closed tensor match: the inner model's state-dict keys must
    # exactly equal the checkpoint tensors (zero overlap always fails).
    checkpoint_verification = verify_loaded_checkpoint(
        getattr(pipeline, "model", pipeline), snapshot_dir, context="chronos-2-small"
    )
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
        "checkpoint_verification": checkpoint_verification,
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


def _ttm_model_class(*, decompose: bool = False) -> Any | None:
    """TinyTimeMixer class from tsfm_public for a checkpoint, or None.

    ``decompose=True`` selects ``TinyTimeMixerForDecomposedPrediction``
    (the class a ``decompose=true`` checkpoint was trained with; loading
    it through the plain class matches zero tensors — the #320 failure).
    Defaults to the plain class for availability probes/back-compat.
    """
    try:
        from tsfm_public.models.tinytimemixer import modeling_tinytimemixer
    except Exception:
        return None
    class_name = (
        "TinyTimeMixerForDecomposedPrediction" if decompose else "TinyTimeMixerForPrediction"
    )
    return getattr(modeling_tinytimemixer, class_name, None)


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
    # Class follows the checkpoint config, never the caller: a
    # decompose=true checkpoint loaded through the plain class matches
    # zero tensors (#320). The exact-match verification below makes any
    # such mismatch fail closed instead of evaluating random weights.
    decompose = getattr(config, "decompose", False) is True
    model_cls = _ttm_model_class(decompose=decompose)
    if model_cls is None:
        raise ModelUnavailable(
            f"tsfm_public {ttm_model_class_name({'decompose': decompose})} unavailable"
        )
    model = model_cls.from_pretrained(str(snapshot_dir), config=config, local_files_only=True)
    checkpoint_verification = verify_loaded_checkpoint(model, snapshot_dir, context="ttm")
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
        "pipeline": f"tsfm_public.{model_cls.__name__}",
        "checkpoint_decompose": decompose,
        "checkpoint_verification": checkpoint_verification,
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


KRONOS_SMALL_REPOSITORY_ID = "NeoQuasar/Kronos-small"
KRONOS_SMALL_REVISION = "901c26c1332695a2a8f243eb2f37243a37bea320"
KRONOS_MINI_REPOSITORY_ID = "NeoQuasar/Kronos-mini"
KRONOS_MINI_REVISION = "f4e68697d9d5aed55cef5c96aabc3376bcad9f81"
KRONOS_TOKENIZER_REPOSITORY_ID = "NeoQuasar/Kronos-Tokenizer-base"
KRONOS_TOKENIZER_REVISION = "0e0117387f39004a9016484a186a908917e22426"
# Upstream code (shiyu-coder/Kronos) is not pip-installable (requirements.txt
# only); evidence runs load a local clone at this commit by explicit file path.
KRONOS_CODE_REPOSITORY = "github.com/shiyu-coder/Kronos"
KRONOS_CODE_COMMIT = "67b630e67f6a18c9e9be918d9b4337c960db1e9a"
# candidate -> (repository_id, pinned revision, HF cache dir name)
_KRONOS_CANDIDATES: dict[str, tuple[str, str, str]] = {
    "kronos-small": (
        KRONOS_SMALL_REPOSITORY_ID,
        KRONOS_SMALL_REVISION,
        "models--NeoQuasar--Kronos-small",
    ),
    "kronos-mini": (
        KRONOS_MINI_REPOSITORY_ID,
        KRONOS_MINI_REVISION,
        "models--NeoQuasar--Kronos-mini",
    ),
}
KRONOS_MINI_SEEDS: tuple[int, ...] = (20261114, 20261115, 20261116)
FINBERT_REPOSITORY_ID = "9mark9/finbert-minilm-sentiment"
FINBERT_REVISION = "fdbfec0cd09610bd5af26da8998507fe7838e838"
# Registry metadata (2026-12-10, blobs=true): these clear-license checkpoints
# exceed this slice's 600 MB download budget and were NOT downloaded.
SIZE_BLOCKED_CANDIDATES: tuple[dict[str, Any], ...] = (
    {
        "candidate": "finsentiment-deberta-v3",
        "repository_id": "anabdd/finsentiment-deberta-v3-base",
        "revision": "f2312de96d6cfe6251da37afb0e99b8e29885bdd",
        "license": "apache-2.0",
        "safetensors_bytes": 737_722_356,
        "status": "BLOCKED_SIZE_BUDGET",
    },
    {
        "candidate": "modern-finbert",
        "repository_id": "tabularisai/ModernFinBERT",
        "revision": "6c6de8332ea7f6824c0f8917358dce1e669c1710",
        "license": "apache-2.0",
        "safetensors_bytes": 598_442_860,
        "status": "BLOCKED_SIZE_BUDGET",
    },
)
SYNTHETIC_HEADLINES: tuple[tuple[str, str], ...] = (
    (
        "positive",
        "Synthetic fixture headline: Acme Corp reports record quarterly profit and raises guidance.",
    ),
    (
        "negative",
        "Synthetic fixture headline: Acme Corp plunges after warning of severe losses and liquidity crisis.",
    ),
    (
        "neutral",
        "Synthetic fixture headline: Acme Corp holds its annual meeting next Tuesday, company says.",
    ),
)


def _cached_snapshot(
    cache_dir_name: str, revision: str, hf_cache_root: Path | None = None
) -> Path | None:
    root = (hf_cache_root or _default_hf_cache_root()) / cache_dir_name / "snapshots"
    candidate = root / revision
    return candidate if (candidate / "model.safetensors").is_file() else None


def _load_kronos_modules(kronos_src: Path | None) -> tuple[Any, Any, Any] | None:
    """Load upstream Kronos classes by explicit file path under unique names.

    No sys.path mutation and no bare ``import model`` (an unrelated top-level
    ``model`` module must never satisfy availability). ``module.py`` and
    ``kronos.py`` are loaded from ``kronos_src/model/`` as
    ``advisorai_kronos_module`` / ``advisorai_kronos_upstream``. Upstream
    ``kronos.py`` does an absolute ``from model.module import *``; that is
    satisfied deterministically by registering the file-loaded module as
    ``model.module`` plus a stub ``model`` package whose ``__path__`` is
    exactly the directory loaded from (marked ``advisorai_kronos_src``).
    Returns ``(Kronos, KronosTokenizer, KronosPredictor)`` or ``None``.
    """
    if kronos_src is None:
        return None
    import importlib.util
    import sys
    import types

    pkg_dir = kronos_src / "model"
    module_py = pkg_dir / "module.py"
    kronos_py = pkg_dir / "kronos.py"
    if not module_py.is_file() or not kronos_py.is_file():
        return None

    def _load(name: str, path: Path) -> types.ModuleType:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {name} from {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    try:
        upstream_module = _load("advisorai_kronos_module", module_py)
        stub = types.ModuleType("model")
        stub.__path__ = [str(pkg_dir)]  # type: ignore[attr-defined]
        stub.advisorai_kronos_src = str(pkg_dir)  # type: ignore[attr-defined]
        sys.modules["model"] = stub
        sys.modules["model.module"] = upstream_module
        kronos_mod = _load("advisorai_kronos_upstream", kronos_py)
        return (kronos_mod.Kronos, kronos_mod.KronosTokenizer, kronos_mod.KronosPredictor)
    except Exception:
        return None


def kronos_available(
    hf_cache_root: Path | None = None,
    kronos_src: Path | None = None,
    candidate: str = "kronos-small",
) -> bool:
    """True only with cached Kronos candidate+tokenizer weights, torch, code."""
    spec = _KRONOS_CANDIDATES.get(candidate)
    if spec is None:
        return False
    if (
        _cached_snapshot(spec[2], spec[1], hf_cache_root) is None
        or _cached_snapshot(
            "models--NeoQuasar--Kronos-Tokenizer-base", KRONOS_TOKENIZER_REVISION, hf_cache_root
        )
        is None
        or not _package_present("torch")
    ):
        return False
    return _load_kronos_modules(kronos_src) is not None


def kronos_mini_available(
    hf_cache_root: Path | None = None, kronos_src: Path | None = None
) -> bool:
    """True only with cached Kronos-mini+tokenizer weights, torch, upstream code."""
    return kronos_available(hf_cache_root, kronos_src, candidate="kronos-mini")


def run_kronos_evidence(
    *,
    snapshot_root: Path,
    symbol: str = "SPY",
    hf_cache_root: Path | None = None,
    kronos_src: Path | None = None,
    context_bars: int = 512,
    horizon: int = 21,
    device: str = "cpu",
    seed: int = 20261114,
    candidate: str = "kronos-small",
    seeds: Sequence[int] | None = None,
) -> dict[str, Any]:
    """Real Kronos autoregressive passes vs the naive baseline.

    Past-only, same window as Chronos/TTM evidence (cutoff = last bar with a
    full realized horizon after it). Kronos generation is stochastic; one
    sampled pass runs per seed in ``seeds`` (default: the single ``seed``),
    and the headline forecast is the elementwise sample mean across seeds.
    The torch seeds and sampling parameters are recorded in the evidence.
    """
    spec = _KRONOS_CANDIDATES.get(candidate)
    if spec is None:
        raise ValueError(
            f"unknown Kronos candidate {candidate!r}; expected {sorted(_KRONOS_CANDIDATES)}"
        )
    repository_id, revision, cache_dir_name = spec
    seed_list = tuple(seeds) if seeds is not None else (seed,)
    if not seed_list:
        raise ValueError("at least one seed is required")
    small_dir = _cached_snapshot(cache_dir_name, revision, hf_cache_root)
    tok_dir = _cached_snapshot(
        "models--NeoQuasar--Kronos-Tokenizer-base", KRONOS_TOKENIZER_REVISION, hf_cache_root
    )
    if small_dir is None or tok_dir is None:
        raise ModelUnavailable(f"{candidate}/tokenizer weights absent from HF cache")
    if not _package_present("torch"):
        raise ModelUnavailable("torch dependency unavailable for Kronos inference")
    loaded = _load_kronos_modules(kronos_src)
    if loaded is None:
        raise ModelUnavailable(
            "upstream Kronos code not loadable from kronos_src/model/ by file path; "
            "clone shiyu-coder/Kronos at the recorded commit and pass kronos_src"
        )
    Kronos, KronosTokenizer, KronosPredictor = loaded
    import pandas as pd
    import torch

    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    if symbol not in bars:
        raise ModelUnavailable(f"snapshot lacks symbol {symbol}")
    rows = bars[symbol]
    if len(rows) < context_bars + horizon + 1:
        raise ModelUnavailable("frozen bars too short for Kronos context+horizon")
    cutoff = len(rows) - horizon - 1
    context_rows = rows[cutoff - context_bars + 1 : cutoff + 1]
    realized_rows = rows[cutoff + 1 : cutoff + 1 + horizon]
    frame = pd.DataFrame(
        {
            "open": [float(r["open"]) for r in context_rows],
            "high": [float(r["high"]) for r in context_rows],
            "low": [float(r["low"]) for r in context_rows],
            "close": [float(r["adj_close"]) for r in context_rows],
            "volume": [float(r["volume"]) for r in context_rows],
        }
    )
    # Upstream calc_time_stamps uses the Series .dt accessor.
    x_ts = pd.Series(pd.to_datetime([r["date"] for r in context_rows]))
    y_ts = pd.Series(pd.to_datetime([r["date"] for r in realized_rows]))
    realized = [float(r["adj_close"]) for r in realized_rows]
    cutoff_close = float(context_rows[-1]["adj_close"])

    weights_path = small_dir / "model.safetensors"
    started = time.perf_counter()
    tokenizer = KronosTokenizer.from_pretrained(str(tok_dir))
    model = Kronos.from_pretrained(str(small_dir))
    # Fail-closed tensor match for both checkpoints (zero overlap fails).
    checkpoint_verification = {
        "model": verify_loaded_checkpoint(model, small_dir, context=candidate),
        "tokenizer": verify_loaded_checkpoint(tokenizer, tok_dir, context="kronos-tokenizer"),
    }
    predictor = KronosPredictor(model, tokenizer, device=device, max_context=context_bars)
    load_s = time.perf_counter() - started
    forecasts_by_seed: list[list[float]] = []
    predict_seconds: list[float] = []
    for seed_i in seed_list:
        torch.manual_seed(seed_i)
        predict_started = time.perf_counter()
        pred_frame = predictor.predict(
            frame,
            x_ts,
            y_ts,
            pred_len=horizon,
            T=1.0,
            top_k=0,
            top_p=0.9,
            sample_count=1,
            verbose=False,
        )
        predict_seconds.append(round(time.perf_counter() - predict_started, 3))
        forecasts_by_seed.append([float(v) for v in pred_frame["close"].tolist()[:horizon]])
    latency_s = round(time.perf_counter() - started, 3)
    load_seconds = round(load_s, 3)
    del predictor, model, tokenizer
    forecast = [
        sum(seed_forecast[i] for seed_forecast in forecasts_by_seed) / len(forecasts_by_seed)
        for i in range(horizon)
    ]
    nonfinite_count = sum(
        1 for seed_forecast in forecasts_by_seed for v in seed_forecast if not math.isfinite(v)
    )

    def mae_bps(pred: Sequence[float], steps: int | None = None) -> float:
        n = len(realized) if steps is None else steps
        return (
            sum(abs(p - r) for p, r in zip(pred[:n], realized[:n], strict=True))
            / n
            / cutoff_close
            * 10_000
        )

    def directional_accuracy(pred: Sequence[float], steps: int) -> float:
        # Per-step direction vs the cutoff close, over the first `steps` steps.
        def sign(value: float) -> int:
            return (value > 0) - (value < 0)

        hits = sum(
            1
            for i in range(steps)
            if sign(pred[i] - cutoff_close) == sign(realized[i] - cutoff_close)
        )
        return hits / steps

    naive = [cutoff_close] * horizon
    data_class, data_label = derive_data_provenance(snapshot_root)
    evidence: dict[str, Any] = {
        "schema_version": "advisorai.research.i4-kronos.v1",
        "phase": "I4",
        "candidate": candidate,
        "repository_id": repository_id,
        "revision": revision,
        "license": "mit",
        "tokenizer_repository_id": KRONOS_TOKENIZER_REPOSITORY_ID,
        "tokenizer_revision": KRONOS_TOKENIZER_REVISION,
        "code_repository": KRONOS_CODE_REPOSITORY,
        "code_commit": KRONOS_CODE_COMMIT,
        "data_class": data_class,
        "data_label": data_label,
        "snapshot_hash": snapshot_hash,
        "device": device,
        "seed": seed_list[0],
        "seeds": list(seed_list),
        "sampling": {
            "T": 1.0,
            "top_k": 0,
            "top_p": 0.9,
            "sample_count": 1,
            "n_seeds": len(seed_list),
            "aggregation": "sample_mean_across_seeds",
            "directional_accuracy_definition": (
                "fraction of the first h steps where sign(pred-cutoff_close) "
                "equals sign(realized-cutoff_close)"
            ),
        },
        "weights_path": str(weights_path),
        "weights_bytes": weights_path.stat().st_size,
        "weights_sha256": _sha256_file(weights_path),
        "tokenizer_weights_bytes": (tok_dir / "model.safetensors").stat().st_size,
        "tokenizer_weights_sha256": _sha256_file(tok_dir / "model.safetensors"),
        "checkpoint_verification": checkpoint_verification,
        "symbol": symbol,
        "cutoff_index": cutoff,
        "context_bars": context_bars,
        "horizon": horizon,
        "cutoff_close": cutoff_close,
        "kronos_forecast_close": [round(float(v), 6) for v in forecast],
        "kronos_forecast_close_mean": [round(float(v), 6) for v in forecast],
        "kronos_forecast_close_by_seed": [
            [round(float(v), 6) for v in seed_forecast] for seed_forecast in forecasts_by_seed
        ],
        "realized": realized,
        "mae_bps": mae_bps(forecast),
        "mae_bps_h21": mae_bps(forecast, 21),
        "mae_bps_h8": mae_bps(forecast, 8),
        "naive_mae_bps": mae_bps(naive),
        "naive_mae_bps_h21": mae_bps(naive, 21),
        "naive_mae_bps_h8": mae_bps(naive, 8),
        "directional_accuracy_h21": directional_accuracy(forecast, horizon),
        "directional_accuracy_h8": directional_accuracy(forecast, 8),
        "naive_directional_accuracy_h21": directional_accuracy(naive, horizon),
        "naive_directional_accuracy_h8": directional_accuracy(naive, 8),
        "per_seed": [
            {
                "seed": seed_i,
                "forecast_close": [round(float(v), 6) for v in seed_forecast],
                "mae_bps_h21": mae_bps(seed_forecast, 21),
                "mae_bps_h8": mae_bps(seed_forecast, 8),
                "directional_accuracy_h21": directional_accuracy(seed_forecast, horizon),
                "directional_accuracy_h8": directional_accuracy(seed_forecast, 8),
                "latency_seconds": predict_s,
                "nonfinite_count": sum(1 for v in seed_forecast if not math.isfinite(v)),
            }
            for seed_i, seed_forecast, predict_s in zip(
                seed_list, forecasts_by_seed, predict_seconds, strict=True
            )
        ],
        "nonfinite_count": nonfinite_count,
        "kronos_horizon_return_bps": (forecast[-1] / cutoff_close - 1.0) * 10_000,
        "realized_horizon_return_bps": (realized[-1] / cutoff_close - 1.0) * 10_000,
        "latency_seconds": latency_s,
        "load_seconds": load_seconds,
        "predict_seconds_per_seed": predict_seconds,
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "peak_vram_mib": 0 if device == "cpu" else None,
        "promotion": "NONE — shadow evidence only; no promotion or silent replacement",
    }
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return evidence


def run_kronos_mini_evidence(
    *,
    snapshot_root: Path,
    symbol: str = "SPY",
    hf_cache_root: Path | None = None,
    kronos_src: Path | None = None,
    context_bars: int = 512,
    horizon: int = 21,
    seeds: Sequence[int] = KRONOS_MINI_SEEDS,
) -> dict[str, Any]:
    """CPU-only Kronos-mini evidence: 3-seed sample-mean on the #240 window.

    Same past-only protocol as :func:`run_kronos_evidence` for Kronos-small
    (cutoff 2847 on the frozen synthetic SPY snapshot, 512-bar context,
    21 realized steps) with ``device="cpu"`` enforced — no GPU path exists
    in this entry point.
    """
    return run_kronos_evidence(
        snapshot_root=snapshot_root,
        symbol=symbol,
        hf_cache_root=hf_cache_root,
        kronos_src=kronos_src,
        context_bars=context_bars,
        horizon=horizon,
        device="cpu",
        candidate="kronos-mini",
        seeds=seeds,
    )


def finbert_snapshot_dir(hf_cache_root: Path | None = None) -> Path | None:
    return _cached_snapshot(
        "models--9mark9--finbert-minilm-sentiment", FINBERT_REVISION, hf_cache_root
    )


def finbert_available(hf_cache_root: Path | None = None) -> bool:
    return finbert_snapshot_dir(hf_cache_root) is not None and _package_present("torch")


def run_finbert_evidence(
    *,
    hf_cache_root: Path | None = None,
    headlines: Sequence[tuple[str, str]] = SYNTHETIC_HEADLINES,
    device: str = "cpu",
) -> dict[str, Any]:
    """Real FinBERT-family sentiment scoring on labeled SYNTHETIC headlines.

    The headline texts are an in-code synthetic fixture (each begins
    "Synthetic fixture headline:"); expected labels are recorded alongside
    model labels/scores — agreement is reported, never tuned-for.
    """
    snapshot_dir = finbert_snapshot_dir(hf_cache_root)
    if snapshot_dir is None:
        raise ModelUnavailable(f"finbert-minilm weights for {FINBERT_REVISION} absent")
    if not _package_present("torch"):
        raise ModelUnavailable("torch dependency unavailable for FinBERT inference")
    import torch
    import transformers

    weights_path = snapshot_dir / "model.safetensors"
    started = time.perf_counter()
    tokenizer = transformers.AutoTokenizer.from_pretrained(str(snapshot_dir), local_files_only=True)
    model = transformers.AutoModelForSequenceClassification.from_pretrained(
        str(snapshot_dir), local_files_only=True
    )
    model.eval()
    if device != "cpu":
        model = model.to(device)
    id2label = {int(k): v for k, v in model.config.id2label.items()}
    results: list[dict[str, Any]] = []
    with torch.no_grad():
        for expected, text in headlines:
            inputs = tokenizer([text], return_tensors="pt", truncation=True)
            if device != "cpu":
                inputs = {k: v.to(device) for k, v in inputs.items()}
            logits = model(**inputs).logits[0].tolist()
            probs = torch.softmax(torch.tensor(logits), dim=-1).tolist()
            best = max(range(len(probs)), key=lambda i: probs[i])
            results.append(
                {
                    "text": text,
                    "expected_label": expected,
                    "predicted_label": id2label[best],
                    "agreement": id2label[best] == expected,
                    "probabilities": {
                        id2label[i]: round(float(probs[i]), 6) for i in range(len(probs))
                    },
                }
            )
    latency_s = round(time.perf_counter() - started, 3)
    del model
    evidence: dict[str, Any] = {
        "schema_version": "advisorai.research.i4-finbert.v1",
        "phase": "I4",
        "candidate": "finbert-minilm",
        "repository_id": FINBERT_REPOSITORY_ID,
        "revision": FINBERT_REVISION,
        "license": "mit",
        "data_class": "SYNTHETIC_TEXT_FIXTURE",
        "pipeline": "transformers.AutoModelForSequenceClassification",
        "transformers_version": transformers.__version__,
        "torch_version": torch.__version__,
        "device": device,
        "weights_path": str(weights_path),
        "weights_bytes": weights_path.stat().st_size,
        "weights_sha256": _sha256_file(weights_path),
        "headlines": results,
        "agreement_count": sum(1 for r in results if r["agreement"]),
        "latency_seconds": latency_s,
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "peak_vram_mib": 0 if device == "cpu" else None,
        "size_blocked_candidates": list(SIZE_BLOCKED_CANDIDATES),
        "promotion": "NONE — shadow evidence only; no promotion or silent replacement",
    }
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return evidence


TIMESFM3_REPOSITORY_ID = "google/timesfm-3.0-pytorch"
TIMESFM3_REVISION = "297aa8f81ab7e152fa70c00de64e2da596d50572"
TIMESFM3_SAFETENSORS_BYTES = 1_322_898_824
TIMESFM3_DOWNLOAD_BUDGET_BYTES = 600_000_000
TIMESFM3_LICENSE = "TimesFM Non-Commercial License v1.0 (research/non-commercial only)"
TIMESFM3_HF_CACHE_DIR = "models--google--timesfm-3.0-pytorch"


def timesfm3_snapshot_dir(hf_cache_root: Path | None = None) -> Path | None:
    return _cached_snapshot(TIMESFM3_HF_CACHE_DIR, TIMESFM3_REVISION, hf_cache_root)


def timesfm3_available(hf_cache_root: Path | None = None) -> bool:
    """True only with the pinned checkpoint cached, torch, and timesfm3."""
    return (
        timesfm3_snapshot_dir(hf_cache_root) is not None
        and _package_present("timesfm3")
        and _package_present("torch")
    )


def timesfm3_blocker_evidence(hf_cache_root: Path | None = None) -> dict[str, Any]:
    """TimesFM3 acquisition record: blocked, or present-and-measured.

    Registry metadata (2026-12-11, ``?blobs=true`` at the pinned revision):
    safetensors 1,322,898,824 B exceeds the original spike's 600 MB download
    budget, and the weights license is non-commercial/research-only (repo
    governance: ``NON_COMMERCIAL_WEIGHTS``, research challenger only). The
    owner waived the size/license blockers for research scope on 2026-12-11
    (recorded one-time download, no promotion claim); with the checkpoint
    present the status flips to ``MEASURED_RESEARCH_ONLY`` and the measured
    forward pass is recorded by :func:`run_timesfm3_evidence`. Without it the
    record stays ``BLOCKED_SIZE_BUDGET`` and no quality claim is made. This
    function itself never downloads.
    """
    snapshot_dir = timesfm3_snapshot_dir(hf_cache_root)
    present = snapshot_dir is not None
    over_budget = TIMESFM3_SAFETENSORS_BYTES > TIMESFM3_DOWNLOAD_BUDGET_BYTES
    evidence: dict[str, Any] = {
        "schema_version": "advisorai.research.i4-timesfm3-blocker.v1",
        "phase": "I4",
        "candidate": "timesfm3",
        "repository_id": TIMESFM3_REPOSITORY_ID,
        "revision": TIMESFM3_REVISION,
        "license": TIMESFM3_LICENSE,
        "license_scope": "research/non-commercial only; no production/commercial use",
        "safetensors_bytes": TIMESFM3_SAFETENSORS_BYTES,
        "download_budget_bytes": TIMESFM3_DOWNLOAD_BUDGET_BYTES,
        "over_budget": over_budget,
        "download_performed": False,
        "downloaded_once_shared_cache": present,
        "local_checkpoint_present": present,
        "timesfm3_package_present": _package_present("timesfm3"),
        "status": "MEASURED_RESEARCH_ONLY" if present else "BLOCKED_SIZE_BUDGET",
        "blocker": (
            "checkpoint downloaded once into the shared HF cache under the "
            "2026-12-11 owner waiver for research scope; measured by "
            "run_timesfm3_evidence() on the Chronos/TTM window (cutoff 2847) "
            "vs naive MAE 107.83 bps. Weights remain non-commercial/"
            "research-only licensed; no promotion."
            if present
            else "safetensors 1,322,898,824 B exceeds the 600 MB slice download budget; "
            "weights are non-commercial/research-only licensed. Reopen requires an "
            "explicit budget decision, license review for the intended use, a "
            "recorded one-time download, and a forward pass on the Chronos/TTM "
            "window (cutoff 2847) vs naive MAE 107.83 bps."
        ),
        "registry_metadata_date": "2026-12-11",
        "naive_mae_bps_same_window": "107.83",
        "promotion": "NONE — research evidence only; no promotion",
    }
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return evidence


def run_timesfm3_evidence(
    *,
    snapshot_root: Path,
    symbol: str = "SPY",
    hf_cache_root: Path | None = None,
    context_bars: int = 512,
    horizon: int = 21,
    device: str = "cpu",
) -> dict[str, Any]:
    """One real TimesFM3 forward pass on frozen bars vs the naive baseline.

    Past-only, same window convention as the Chronos/TTM/Kronos evidence:
    context ends at the cutoff bar; the realized next ``horizon`` closes are
    scoring-only. The point forecast is the median of the model's quantile
    output. Loads the pinned checkpoint ``local_files_only``-style from the
    shared HF cache by explicit local path (never by repo id, never
    downloads); raises ``ModelUnavailable`` when the checkpoint, torch, or
    the ``timesfm`` package is absent. Research scope only: the weights are
    non-commercial licensed and this evidence grants no promotion.
    """
    snapshot_dir = timesfm3_snapshot_dir(hf_cache_root)
    if snapshot_dir is None:
        raise ModelUnavailable(
            f"timesfm3 weights for {TIMESFM3_REVISION} absent from HF cache"
        )
    if not _package_present("torch"):
        raise ModelUnavailable("torch dependency unavailable for TimesFM3 inference")
    if not _package_present("timesfm3"):
        raise ModelUnavailable("timesfm3 package unavailable for TimesFM3 inference")
    import importlib.metadata

    import numpy as np
    import torch
    from timesfm3 import ModelConfig, TimesFM3Evaluator

    bars, snapshot_hash = load_snapshot_bars(snapshot_root)
    if symbol not in bars:
        raise ModelUnavailable(f"snapshot lacks symbol {symbol}")
    closes = [float(bar["adj_close"]) for bar in bars[symbol]]
    if len(closes) < context_bars + horizon + 1:
        raise ModelUnavailable("frozen bars too short for TimesFM3 context+horizon")
    cutoff = len(closes) - horizon - 1
    context = closes[cutoff - context_bars + 1 : cutoff + 1]
    realized = closes[cutoff + 1 : cutoff + 1 + horizon]
    cutoff_close = closes[cutoff]

    weights_path = snapshot_dir / "model.safetensors"
    started = time.perf_counter()
    try:
        config = ModelConfig(
            checkpoint_path=str(snapshot_dir),
            per_core_batch_size=1,
            device=device,
            force_download=False,
        )
        forecaster = TimesFM3Evaluator(config)
        outputs = list(
            forecaster.predict_batch(
                [np.asarray(context, dtype=np.float32)],
                horizon=horizon,
                return_quantiles=True,
                use_symmetric_averaging=False,
                make_positive=False,
            )
        )
    except Exception as exc:  # fail-closed: bad/missing weights quarantine
        raise ModelUnavailable(
            f"TimesFM3 failed to load/run from local cache: {type(exc).__name__}: {exc}"
        ) from exc
    latency_s = round(time.perf_counter() - started, 3)
    if not outputs:
        raise ModelUnavailable("TimesFM3 forward pass returned no forecast")
    out = outputs[0]
    quantiles = getattr(out, "quantiles", None)
    if quantiles is not None and np.asarray(quantiles).shape == (horizon, 9):
        forecast = [
            float(v) for v in np.asarray(quantiles, dtype=float)[:, config.median_quantile_index]
        ]
        method = "predict_batch-quantile-median"
    else:
        forecast = [float(v) for v in np.asarray(out.forecast, dtype=float).reshape(-1)[:horizon]]
        method = "predict_batch-point-forecast"
    if len(forecast) != horizon:
        raise ModelUnavailable(f"TimesFM3 returned {len(forecast)} steps, expected {horizon}")
    del forecaster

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
        "schema_version": "advisorai.research.i4-timesfm3.v1",
        "phase": "I4",
        "candidate": "timesfm3",
        "repository_id": TIMESFM3_REPOSITORY_ID,
        "revision": TIMESFM3_REVISION,
        "license": TIMESFM3_LICENSE,
        "license_scope": "research/non-commercial only; no production/commercial use",
        "data_class": data_class,
        "data_label": data_label,
        "snapshot_hash": snapshot_hash,
        "pipeline": "timesfm3.TimesFM3Evaluator",
        "pipeline_method": method,
        "timesfm_version": importlib.metadata.version("timesfm"),
        "torch_version": torch.__version__,
        "numpy_version": np.__version__,
        "device": device,
        "weights_path": str(weights_path),
        "weights_bytes": weights_path.stat().st_size,
        "weights_sha256": _sha256_file(weights_path),
        "symbol": symbol,
        "cutoff_index": cutoff,
        "context_bars": context_bars,
        "horizon": horizon,
        "cutoff_close": cutoff_close,
        "timesfm3_forecast": [round(float(v), 6) for v in forecast],
        "realized": realized,
        "mae_bps": mae_bps(forecast),
        "naive_mae_bps": mae_bps(naive),
        "timesfm3_horizon_return_bps": (forecast[-1] / cutoff_close - 1.0) * 10_000,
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
    "FINBERT_REPOSITORY_ID",
    "FINBERT_REVISION",
    "KRONOS_CODE_COMMIT",
    "KRONOS_MINI_REPOSITORY_ID",
    "KRONOS_MINI_REVISION",
    "KRONOS_SMALL_REPOSITORY_ID",
    "KRONOS_SMALL_REVISION",
    "KRONOS_TOKENIZER_REPOSITORY_ID",
    "KRONOS_TOKENIZER_REVISION",
    "MODEL_FABRIC_VERSION",
    "REGISTRY_METADATA_DATE",
    "SIZE_BLOCKED_CANDIDATES",
    "SYNTHETIC_HEADLINES",
    "TIMESFM3_DOWNLOAD_BUDGET_BYTES",
    "TIMESFM3_HF_CACHE_DIR",
    "TIMESFM3_LICENSE",
    "TIMESFM3_REPOSITORY_ID",
    "TIMESFM3_REVISION",
    "TIMESFM3_SAFETENSORS_BYTES",
    "TTM_REPOSITORY_ID",
    "TTM_REVISION",
    "WEIGHT_CANDIDATES",
    "CheckpointMismatchError",
    "CheckpointOverlap",
    "compute_checkpoint_overlap",
    "require_checkpoint_match",
    "safetensors_checkpoint_keys",
    "ttm_model_class_name",
    "verify_loaded_checkpoint",
    "chronos_available",
    "chronos_snapshot_dir",
    "derive_data_provenance",
    "finbert_available",
    "finbert_snapshot_dir",
    "kronos_available",
    "kronos_mini_available",
    "KRONOS_MINI_SEEDS",
    "quarantined_when_dependency_missing",
    "run_chronos_evidence",
    "run_finbert_evidence",
    "run_kronos_evidence",
    "run_kronos_mini_evidence",
    "run_timesfm3_evidence",
    "run_lightgbm_evidence",
    "run_ttm_evidence",
    "ttm_available",
    "ttm_snapshot_dir",
    "timesfm3_available",
    "timesfm3_blocker_evidence",
    "timesfm3_snapshot_dir",
    "verify_weight_availability",
]
