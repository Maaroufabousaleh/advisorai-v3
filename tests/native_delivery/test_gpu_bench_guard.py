"""Exercise GPU benchmark admission without importing torch or running a model."""

from __future__ import annotations

import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(SCRIPTS))

import gpu_bench_guard  # noqa: E402
import run_gpu_bench  # noqa: E402
import run_kronos_real_bench  # noqa: E402
import run_multiwindow_bench  # noqa: E402


def _clear_hold_env(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ADVISORAI_RUN_GPU_BENCH", raising=False)


def _touch_hold(home: Path) -> None:
    marker = home / ".config" / "advisorai" / "gpu-bench.disabled"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()


@pytest.mark.parametrize(
    ("script", "args"),
    [
        ("run_gpu_bench.py", []),
        ("run_multiwindow_bench.py", []),
        ("run_kronos_real_bench.py", ["--provider-root", "missing", "--manifest", "missing"]),
        ("run_kronos_real_bench.py", ["--worker-kronos", "m", "r", "in", "out", "src"]),
        ("run_kronos_real_bench.py", ["--worker-chronos", "in", "out"]),
    ],
)
def test_blocked_before_loading_models_or_data(tmp_path: Path, script: str, args: list[str]) -> None:
    env = dict(os.environ, HOME=str(tmp_path), CUDA_VISIBLE_DEVICES="")
    env.pop("ADVISORAI_RUN_GPU_BENCH", None)
    command = [sys.executable, "-S", str(SCRIPTS / script), *args]

    blocked = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
    assert blocked.returncode != 0
    assert "require explicit" in blocked.stderr

    _touch_hold(tmp_path)
    env["ADVISORAI_RUN_GPU_BENCH"] = "1"
    held = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
    assert held.returncode != 0
    assert "local safety hold" in held.stderr


def test_guard_matrix_hermetic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_hold_env(monkeypatch, tmp_path)
    assert gpu_bench_guard.gpu_block_reason() == (
        "GPU benchmarks require explicit ADVISORAI_RUN_GPU_BENCH=1"
    )

    monkeypatch.setenv("ADVISORAI_RUN_GPU_BENCH", "1")
    assert gpu_bench_guard.gpu_block_reason() is None
    gpu_bench_guard.require_gpu_benchmark()

    _touch_hold(tmp_path)
    assert "local safety hold" in (gpu_bench_guard.gpu_block_reason() or "")
    with pytest.raises(SystemExit, match="No CUDA work started"):
        gpu_bench_guard.require_gpu_benchmark()


@pytest.mark.parametrize("opt_in", [None, "1"])
def test_unverifiable_hold_marker_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opt_in: str | None
) -> None:
    _clear_hold_env(monkeypatch, tmp_path)
    if opt_in is not None:
        monkeypatch.setenv("ADVISORAI_RUN_GPU_BENCH", opt_in)

    class _Unverifiable:
        def __truediv__(self, _other: str) -> "_Unverifiable":
            return self

        def lstat(self) -> None:
            raise PermissionError("cannot stat hold marker")

    class _FakePath:
        @staticmethod
        def home() -> _Unverifiable:
            return _Unverifiable()

    monkeypatch.setattr(gpu_bench_guard, "Path", _FakePath)
    assert gpu_bench_guard.gpu_block_reason() == "cannot verify the local GPU benchmark hold"
    with pytest.raises(SystemExit, match="No CUDA work started"):
        gpu_bench_guard.require_gpu_benchmark()


def test_direct_cuda_workers_honor_hold_and_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module, cases in (
        (run_gpu_bench, run_gpu_bench.CASES),
        (run_multiwindow_bench, run_multiwindow_bench.CONFIGS),
    ):
        home = tmp_path / module.__name__
        _clear_hold_env(monkeypatch, home)
        cuda_case = next(c for c in cases if c.device == "cuda")
        with pytest.raises(SystemExit, match="require explicit"):
            module.run_worker(cuda_case, tmp_path, tmp_path)

        _touch_hold(home)
        monkeypatch.setenv("ADVISORAI_RUN_GPU_BENCH", "1")
        with pytest.raises(SystemExit, match="local safety hold"):
            module.run_worker(cuda_case, tmp_path, tmp_path)
        monkeypatch.delenv("ADVISORAI_RUN_GPU_BENCH")


def test_kronos_skip_gpu_path_bypasses_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without --skip-gpu the parent must ask the guard; --skip-gpu must not.
    monkeypatch.setattr(
        run_kronos_real_bench,
        "require_gpu_benchmark",
        lambda: (_ for _ in ()).throw(AssertionError("guard called on CPU-only smoke")),
    )

    class _StopAfterGuard(Exception):
        pass

    def _stop(_provider_root, _manifest):
        raise _StopAfterGuard

    monkeypatch.setattr(run_kronos_real_bench, "load_panels", _stop)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_kronos_real_bench.py",
            "--provider-root",
            "missing",
            "--manifest",
            "missing",
            "--skip-gpu",
            "--work-dir",
            str(tmp_path),
            "--evidence-out",
            str(tmp_path / "evidence.json"),
        ],
    )
    with pytest.raises(_StopAfterGuard):
        run_kronos_real_bench.main()


def test_cpu_only_runner_selection_bypasses_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _StopAtMaterialize(Exception):
        pass

    def _stop(_root):
        raise _StopAtMaterialize

    fake = types.SimpleNamespace(materialize=_stop)
    monkeypatch.setitem(sys.modules, "advisorai.research.synthetic", fake)
    monkeypatch.setattr(
        run_gpu_bench,
        "require_gpu_benchmark",
        lambda: (_ for _ in ()).throw(AssertionError("guard called for CPU-only selection")),
    )
    monkeypatch.setattr(
        run_multiwindow_bench,
        "require_gpu_benchmark",
        lambda: (_ for _ in ()).throw(AssertionError("guard called for CPU-only selection")),
    )

    monkeypatch.setattr(
        sys,
        "argv",
        ["run_gpu_bench.py", "--cases", "kronos-small/cpu/fp32", "--snapshot-root", str(tmp_path)],
    )
    with pytest.raises(_StopAtMaterialize):
        run_gpu_bench.main()

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_multiwindow_bench.py",
            "--configs",
            "ttm-r3-asmeasured/cpu/fp32",
            "--snapshot-root",
            str(tmp_path),
        ],
    )
    with pytest.raises(_StopAtMaterialize):
        run_multiwindow_bench.main()
