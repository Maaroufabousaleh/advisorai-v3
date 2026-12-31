"""GPU benchmark harness: window protocol + skip-guarded CUDA smoke.

CPU-safe CI contract:
- the #240 window invariants (cutoff 2847, naive MAE 107.83 bps) are
  checked on the deterministic synthetic fixture with no torch import;
- the BGE text set is deterministic and sized 100 x batch 32;
- one real CUDA forward pass (TTM-R2) runs only when torch CUDA and the
  cached weights are present -- otherwise skipped, never downloaded.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

_spec = importlib.util.spec_from_file_location(
    "run_gpu_bench", REPO_ROOT / "scripts" / "run_gpu_bench.py"
)
assert _spec is not None and _spec.loader is not None
gpu_bench = importlib.util.module_from_spec(_spec)
sys.modules["run_gpu_bench"] = gpu_bench
_spec.loader.exec_module(gpu_bench)

from advisorai.research.synthetic import materialize  # noqa: E402


@pytest.fixture(scope="module")
def frozen_snapshot(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("gpu-bench") / "synthetic-daily-2015-2025-v1"
    materialize(root)
    return root


def test_window_matches_pr240_protocol(frozen_snapshot: Path) -> None:
    win = gpu_bench.window(frozen_snapshot)
    assert win["cutoff_index"] == gpu_bench.EXPECTED_CUTOFF == 2847
    assert len(win["context"]) == 512
    assert len(win["realized"]) == 21
    naive = gpu_bench.mae_bps(
        [win["cutoff_close"]] * 21, win["realized"], win["cutoff_close"]
    )
    assert naive == pytest.approx(107.83, abs=0.01)


def test_bge_texts_deterministic_batch32() -> None:
    texts = gpu_bench.bge_texts()
    assert texts == gpu_bench.bge_texts()
    assert len(texts) == 100
    assert gpu_bench.BGE_BATCH == 32
    assert len({t.split(":")[0] for t in texts}) == 100


def test_case_table_covers_profiles() -> None:
    names = {case.name for case in gpu_bench.CASES}
    for required in (
        "kronos-small/cpu/fp32",
        "kronos-small/cuda/fp32",
        "kronos-small/cuda/fp16",
        "kronos-base/cuda/fp16",
        "chronos-2-small/cpu/fp32",
        "chronos-2-small/cuda/fp16",
        "chronos-2/cuda/fp16",
        "ttm-r2/cpu/fp32",
        "ttm-r2/cuda/fp32",
        "ttm-r3/cuda/fp32",
        "bge-small/cpu/fp32",
        "bge-small/cuda/fp32",
    ):
        assert required in names


def _cuda_ttm_ready() -> bool:
    from gpu_bench_guard import gpu_block_reason

    if gpu_block_reason():
        return False
    if importlib.util.find_spec("torch") is None:
        return False
    import torch

    return bool(torch.cuda.is_available()) and (
        gpu_bench.hf_snapshot_dir(gpu_bench.TTM_R2_REPO, gpu_bench.TTM_R2_REVISION) is not None
    )


@pytest.mark.skipif(
    not _cuda_ttm_ready(), reason="GPU benchmark disabled or CUDA/weights unavailable"
)
def test_ttm_r2_cuda_forward_pass(frozen_snapshot: Path) -> None:
    case = next(c for c in gpu_bench.CASES if c.name == "ttm-r2/cuda/fp32")
    result = gpu_bench.run_worker(case, frozen_snapshot, Path("/tmp/kronos-src"))
    assert result["status"] == "ok", result.get("error")
    assert result["peak_vram_mib"] > 0
    assert result["peak_ram_delta_mib"] >= 0
    assert result["infer_seconds_median"] > 0
    assert result["mae_bps"] == pytest.approx(153.16, abs=1.0)
