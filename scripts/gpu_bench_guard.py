"""Admission for GPU benchmark runners (including isolated GPU venvs)."""

from __future__ import annotations

import os
from pathlib import Path


def gpu_block_reason() -> str | None:
    """A persistent machine hold overrides even an inherited opt-in."""
    marker = Path.home() / ".config" / "advisorai" / "gpu-bench.disabled"
    try:
        marker.lstat()
    except FileNotFoundError:
        pass
    except (RuntimeError, OSError):
        return "cannot verify the local GPU benchmark hold"
    else:
        return f"local safety hold at {marker}"
    if os.environ.get("ADVISORAI_RUN_GPU_BENCH") != "1":
        return "GPU benchmarks require explicit ADVISORAI_RUN_GPU_BENCH=1"
    return None


def require_gpu_benchmark() -> None:
    reason = gpu_block_reason()
    if reason:
        raise SystemExit(f"GPU benchmark blocked: {reason}. No CUDA work started.")
