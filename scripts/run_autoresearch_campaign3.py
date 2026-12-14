"""Autoresearch Campaign 3 executor (preregistered 2026-12-13).

Executes exactly the contract in
``docs/plans/autoresearch-campaign3-preregistration-2026-12-13.md``
(frozen before any trial; refuses to run unless that document is in
HEAD). Dual-arm matched comparison on the v2 FeatureFrame contract
(#330): Arm A deterministic ( six frozen specs, no LLM), then Arm B
Hermes autoresearch v2. Identical gates/harness/incumbent both arms;
candidate evaluation in the v2 bwrap no-network runner (fail-closed
on missing deps — no subprocess or legacy-closes fallback). Arm B
generation is the #303 isolated pattern with the #332-hardened
relay: host LiteLLM proxy -> host UDS relay -> bwrap
``--unshare-all`` (no ``--share-net``) -> in-sandbox relay shim ->
Hermes. The real OpenRouter key is resolved (CredentialResolver,
LITELLM scope) into the proxy process only; the sandbox gets a
synthetic key. Budgets Arm B: trials <= 12, calls <= 40 counted at
dispatch (loop) and observed at the proxy, wall <= 1800 s, $0.
Env gate: refuses unless ``ADVISORAI_RUN_CAMPAIGN3=1``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets as _secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from advisorai.research.autoresearch import (  # noqa: E402
    ArtifactMissingError,
    BarsData,
    CampaignSpec,
    CandidateContractError,
    CandidateProposal,
    GeneratorContext,
    GeneratorExhausted,
    GeneratorInfrastructureFailure,
    candidate_contract_text_v2,
    evaluate_candidate_code,
    evaluate_incumbent,
    evaluate_scores,
    run_campaign,
    validate_candidate_code,
    validate_candidate_contract,
    wait_for_uds_socket,
)
from advisorai.research.registry import ResearchRegistry  # noqa: E402

PREREG_PATH = "docs/plans/autoresearch-campaign3-preregistration-2026-12-13.md"
SCHEMA = "advisorai.autoresearch-campaign3/v1"
PER_GENERATION_CALL_CAP = 5
CAMPAIGN_CALL_CAP = 40
PER_GENERATION_WALL_SECONDS = 300.0
UPSTREAM_MODEL = "openrouter/meta/muse-ember-1.1:free"
RELAY_START_ATTEMPTS = 3
RELAY_START_ATTEMPT_SECONDS = 15.0
HYPOTHESIS_FAMILIES_B = (
    "low-volatility (rank by -realized_vol_20 / reward-to-vol)",
    "liquidity-conditioned momentum (mom63-5 within dollar-volume terciles)",
    "volume-momentum interaction",
    "reversal-refinement (campaign-2 T0 lineage)",
)
HYPOTHESIS_FAMILIES_A = (
    "low-volatility",
    "liquidity-conditioned momentum",
    "volume-momentum interaction",
    "vol-scaled momentum refinement",
)
_CRASH_PLACEHOLDER_SHA256 = hashlib.sha256(b"# generator failed\n").hexdigest()
_CONTRACT_TOKENS = (
    "candidate_contract_violated",
    "candidate_import_forbidden",
    "candidate_dunder_forbidden",
    "candidate_name_forbidden",
    "candidate_node_forbidden",
    "candidate_importfrom_forbidden",
    "candidate_score_missing",
    "candidate_not_python",
)
REGIMES = (
    ("le2019", (2016, 2017, 2018, 2019)),
    ("2020", (2020,)),
    ("ge2021", (2021, 2022)),
)

_MOM_HELPER = '''

def _mom(frame, symbol, idx, skip, lookback):
    closes = frame["close"].get(symbol)
    if closes is None or idx < lookback or idx >= len(closes):
        return None
    cur = closes[idx - skip]
    old = closes[idx - lookback]
    if cur is None or old is None or cur <= 0 or old <= 0:
        return None
    if not math.isfinite(cur) or not math.isfinite(old):
        return None
    return cur / old - 1.0


def _liq_rank(frame, symbol, idx):
    ranks = frame["ranks"].get("liquidity_20")
    if ranks is None:
        return None
    row = ranks.get(symbol)
    if row is None or idx < 0 or idx >= len(row):
        return None
    v = row[idx]
    if v is None or not math.isfinite(v):
        return None
    return v


def _vol(frame, symbol, idx):
    vols = frame["realized_vol_20"].get(symbol)
    if vols is None or idx < 0 or idx >= len(vols):
        return None
    v = vols[idx]
    if v is None or not math.isfinite(v) or v <= 0:
        return None
    return v
'''

ARM_A_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "low-volatility",
        "rank by negative realized_vol_20 (low-volatility)",
        "# family: low-volatility\n"
        "# hypothesis: rank by negative realized_vol_20 (low-volatility)\n"
        "import math\n"
        + _MOM_HELPER
        + '''

def score(frame, symbol, idx):
    vols = frame["realized_vol_20"].get(symbol)
    if vols is None or idx < 0 or idx >= len(vols):
        return None
    vol = vols[idx]
    if vol is None or not math.isfinite(vol):
        return None
    return -vol
''',
    ),
    (
        "liquidity-conditioned momentum",
        "mom63-5 shrunk x0.25 in bottom dollar-volume tercile",
        "# family: liquidity-conditioned momentum\n"
        "# hypothesis: mom63-5 shrunk x0.25 in bottom dollar-volume tercile\n"
        "import math\n"
        + _MOM_HELPER
        + '''

def score(frame, symbol, idx):
    mom = _mom(frame, symbol, idx, 5, 63)
    lr = _liq_rank(frame, symbol, idx)
    if mom is None or lr is None:
        return None
    if lr < 1.0 / 3.0:
        return mom * 0.25
    return mom
''',
    ),
    (
        "liquidity-conditioned momentum",
        "mom63-5 with tercile ladder x0.25/x0.5/x1.0 by liquidity_20 rank",
        "# family: liquidity-conditioned momentum\n"
        "# hypothesis: mom63-5 tercile ladder x0.25/x0.5/x1.0 by liquidity rank\n"
        "import math\n"
        + _MOM_HELPER
        + '''

def score(frame, symbol, idx):
    mom = _mom(frame, symbol, idx, 5, 63)
    lr = _liq_rank(frame, symbol, idx)
    if mom is None or lr is None:
        return None
    if lr < 1.0 / 3.0:
        return mom * 0.25
    if lr < 2.0 / 3.0:
        return mom * 0.5
    return mom
''',
    ),
    (
        "volume-momentum interaction",
        "mom63-5 interacted with liquidity_20 pct rank",
        "# family: volume-momentum interaction\n"
        "# hypothesis: mom63-5 interacted with liquidity_20 pct rank\n"
        "import math\n"
        + _MOM_HELPER
        + '''

def score(frame, symbol, idx):
    mom = _mom(frame, symbol, idx, 5, 63)
    lr = _liq_rank(frame, symbol, idx)
    if mom is None or lr is None:
        return None
    return mom * lr
''',
    ),
    (
        "vol-scaled momentum refinement",
        "mom12_1 divided by realized_vol_20",
        "# family: vol-scaled momentum refinement\n"
        "# hypothesis: mom12_1 divided by realized_vol_20\n"
        "import math\n"
        + _MOM_HELPER
        + '''

def score(frame, symbol, idx):
    mom = _mom(frame, symbol, idx, 21, 252)
    vol = _vol(frame, symbol, idx)
    if mom is None or vol is None:
        return None
    return mom / vol
''',
    ),
    (
        "vol-scaled momentum refinement",
        "mom63-5 divided by realized_vol_20",
        "# family: vol-scaled momentum refinement\n"
        "# hypothesis: mom63-5 divided by realized_vol_20\n"
        "import math\n"
        + _MOM_HELPER
        + '''

def score(frame, symbol, idx):
    mom = _mom(frame, symbol, idx, 5, 63)
    vol = _vol(frame, symbol, idx)
    if mom is None or vol is None:
        return None
    return mom / vol
''',
    ),
)


def classify_failure(
    *,
    verdict: str,
    metrics: dict[str, object] | None,
    reasons: tuple[str, ...],
    detail: dict[str, object] | None,
) -> str:
    """Frozen failure taxonomy (campaign-2 mapping, reused verbatim)."""
    if metrics is not None:
        return "model" if metrics.get("mean_ic") is None else "evaluated"
    failure_type = str((detail or {}).get("failure_type") or "")
    reason_text = " ".join(reasons or ())
    detail_message = str((detail or {}).get("failure_message") or "")
    if failure_type == "GeneratorInfrastructureFailure" or "SandboxUnavailable" in reason_text:
        return "infra"
    if failure_type == "ArtifactMissingError":
        return "prompt"
    if failure_type == "CandidateContractError" or any(
        token in reason_text for token in _CONTRACT_TOKENS
    ):
        return "contract"
    if (
        failure_type == "CandidateTimeout"
        or verdict == "timeout"
        or "hermes_wall_time_budget_exceeded" in (reason_text + detail_message)
        or "upstream_call_cap_breached" in (reason_text + detail_message)
    ):
        return "model"
    return "unclassified"


_INTERFACE_APPENDIX_V2 = """

## Candidate interface v2 (exact — overrides "output code only" above)
Use the write_file tool exactly once to write /sandbox/candidate.py
implementing ONE candidate. Use no other tool. Then reply with the
single word done.

score(frame, symbol, idx) -> float | None where frame is the immutable
plain-dict FeatureFrame payload (version 2), PIT-sliced so no row beyond
idx exists, frame['asof'][idx] is the decision date, and idx is the
signal-date index. Per-symbol tuples align with frame['calendar']:
open/high/low/close/volume, dollar_volume (close*volume approx),
log_return, realized_vol_20, liquidity_20 (20d mean dollar volume), and
ranks[feature][symbol] = per-date cross-sectional pct rank in [0, 1].
Higher score means stronger expected next-period return. Constraints:
import math only; pure function; no I/O, no network, no randomness, no
time; return None on insufficient or invalid data. The first two lines
of candidate.py must be comments:
# family: <exactly one of the families listed above>
# hypothesis: <one-line hypothesis summary>
""" + "\n" + candidate_contract_text_v2() + "\n"

_FAMILY_RE = re.compile(r"^#\s*family:\s*(.+?)\s*$", re.MULTILINE)
_HYPOTHESIS_RE = re.compile(r"^#\s*hypothesis:\s*(.+?)\s*$", re.MULTILINE)


class DeterministicGenerator:
    """Arm A: frozen specs verbatim, zero LLM calls. Live-code posture:
    candidates execute only in the loop's bwrap v2 runner."""

    expected_calls_per_proposal = 1
    requires_bwrap_sandbox = True

    def __init__(self, specs: tuple[tuple[str, str, str], ...]) -> None:
        self._specs = specs
        self.codes: dict[int, str] = {}

    def generate(self, context: GeneratorContext) -> CandidateProposal:
        family, hypothesis, code = self._specs[context.trial_index]
        self.codes[context.trial_index] = code
        return CandidateProposal(
            hypothesis_summary=hypothesis, code=code, family=family, calls_used=0
        )


def _load_smoke():
    spec = importlib.util.spec_from_file_location(
        "hermes_real_model_smoke", ROOT / "scripts" / "run_hermes_real_model_smoke.py"
    )
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError("hermes_smoke_unavailable")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _relay_core():
    """Stdlib relay core loaded by file (no heavy capabilities package)."""
    spec = importlib.util.spec_from_file_location(
        "loopback_relay_core",
        ROOT / "src" / "advisorai" / "capabilities" / "loopback_relay.py",
    )
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError("loopback_relay_core_unavailable")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_RELAY_CORE = _relay_core()


def _start_relay_with_retry(
    *,
    spawn: Callable[[], subprocess.Popen[str]],
    uds_path: Path,
    attempts: int = RELAY_START_ATTEMPTS,
    per_attempt_seconds: float = RELAY_START_ATTEMPT_SECONDS,
    log_path: Path | None = None,
) -> subprocess.Popen[str]:
    """Bounded #332-hardened relay startup (connect-probe readiness,
    verified stale cleanup, typed failure with diagnostics)."""
    diagnostics: list[str] = []
    for attempt in range(1, attempts + 1):
        try:
            uds_path.unlink(missing_ok=True)
        except OSError as exc:
            raise GeneratorInfrastructureFailure(
                f"loopback_relay_stale_socket_unremovable:{exc}",
                kind="relay_stale_socket",
            ) from exc
        if uds_path.is_socket() or uds_path.exists():
            raise GeneratorInfrastructureFailure(
                f"loopback_relay_stale_socket_unremovable:{uds_path}",
                kind="relay_stale_socket",
            )
        proc = spawn()
        if wait_for_uds_socket(proc, uds_path, timeout_seconds=per_attempt_seconds):
            return proc
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        diagnostics.append(f"attempt{attempt}:exit={proc.poll()}")
    tail = ""
    if log_path is not None and log_path.is_file():
        tail = log_path.read_text(encoding="utf-8", errors="ignore")[-300:]
        tail = " ".join(tail.split())[-300:]
    raise GeneratorInfrastructureFailure(
        (
            "loopback_relay_host_failed:uds_not_ready:"
            + ";".join(diagnostics)
            + f":log_tail={tail}"
        )[:500],
        kind="relay_uds_not_ready",
    )


class IsolatedHermesGeneratorV2:
    """Arm B generator: loopback proxy + isolated netns relay (campaign-2
    pattern). ``expected_calls_per_proposal`` is the enforced
    per-generation observed-call cap, so the loop's count-at-dispatch
    budget check is exact."""

    expected_calls_per_proposal = PER_GENERATION_CALL_CAP
    requires_bwrap_sandbox = True

    def __init__(
        self,
        *,
        work_root: Path,
        secrets_path: Path,
        hermes_venv: Path,
        litellm_venv: Path,
        hermes_clone: Path,
        deadline_monotonic: float,
    ) -> None:
        self._work_root = work_root
        self._secrets_path = secrets_path
        self._hermes_venv = hermes_venv
        self._litellm_venv = litellm_venv
        self._hermes_clone = hermes_clone
        self._deadline = deadline_monotonic
        self.calls_observed_total = 0
        self.details: list[dict[str, object]] = []
        self.codes: dict[int, str] = {}
        self._real_values: list[str] = []

    def generate(self, context: GeneratorContext) -> CandidateProposal:
        remaining_calls = CAMPAIGN_CALL_CAP - self.calls_observed_total
        if remaining_calls < 1:
            raise GeneratorExhausted("campaign_call_cap_observed_exhausted")
        remaining_wall = self._deadline - time.monotonic()
        if remaining_wall < 30:
            raise GeneratorExhausted("campaign_wall_reserve_exhausted")
        per_gen_cap = min(PER_GENERATION_CALL_CAP, remaining_calls)
        gen_wall = min(PER_GENERATION_WALL_SECONDS, max(20.0, remaining_wall - 20.0))
        smoke = _load_smoke()
        trial_work = self._work_root / f"trial-{context.trial_index:02d}"
        sandbox_dir = trial_work / "sandbox"
        (sandbox_dir / "hermes-home").mkdir(parents=True, exist_ok=True)
        (sandbox_dir / "tmp").mkdir(parents=True, exist_ok=True)
        full_prompt = context.prompt + _INTERFACE_APPENDIX_V2
        detail: dict[str, object] = {
            "trial_index": context.trial_index,
            "per_generation_cap": per_gen_cap,
            "status": "not_run",
            "prompt_sha256": hashlib.sha256(full_prompt.encode()).hexdigest(),
        }
        proxy_proc: subprocess.Popen[str] | None = None
        relay_proc: subprocess.Popen[str] | None = None
        proxy_uds_path: Path | None = None
        relay_log_path: Path | None = None
        code = ""
        try:
            real_key, key_source = smoke._resolve_openrouter_key(self._secrets_path)
            synthetic_key = "sk-campaign3-" + _secrets.token_urlsafe(24)
            self._real_values.extend([real_key, synthetic_key])
            detail["credential_source_name"] = key_source
            port = smoke._find_free_port()
            base_url = f"http://127.0.0.1:{port}/v1"
            (sandbox_dir / "hermes-home" / "config.yaml").write_text(
                smoke.build_hermes_config(base_url), encoding="utf-8"
            )
            proxy_cfg = trial_work / "litellm-config.yaml"
            proxy_cfg.write_text(smoke.build_proxy_config(), encoding="utf-8")
            proxy_log_path = trial_work / "proxy.log"
            (trial_work / "proxy-home").mkdir(parents=True, exist_ok=True)
            proxy_env = {
                "OPENROUTER_API_KEY": real_key,
                "LITELLM_MASTER_KEY": synthetic_key,
                "HOME": str(trial_work / "proxy-home"),
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "PYTHONUNBUFFERED": "1",
            }
            with proxy_log_path.open("w", encoding="utf-8") as log_fh:
                proxy_proc = subprocess.Popen(
                    [
                        str(self._litellm_venv / "bin" / "litellm"),
                        "--config",
                        str(proxy_cfg),
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                    ],
                    env=proxy_env,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                models_ok = False
                ready_deadline = time.monotonic() + 90
                last_error = ""
                while time.monotonic() < ready_deadline:
                    if proxy_proc.poll() is not None:
                        last_error = f"proxy_exited:{proxy_proc.returncode}"
                        break
                    try:
                        payload = smoke._http_get_json(
                            f"{base_url}/models", synthetic_key
                        )
                        ids = [
                            str(item.get("id"))
                            for item in payload.get("data", [])  # type: ignore[union-attr]
                            if isinstance(item, dict)
                        ]
                        detail["proxy_model_ids"] = ids
                        models_ok = ids == [smoke.PROXY_ALIAS]
                        last_error = "" if models_ok else f"proxy_models_mismatch:{ids}"
                        if models_ok:
                            break
                    except (OSError, subprocess.SubprocessError, TimeoutError, ValueError) as exc:
                        last_error = type(exc).__name__
                    time.sleep(1.0)
                if not models_ok:
                    raise GeneratorInfrastructureFailure(
                        f"proxy_not_ready:{last_error}", kind="proxy_not_ready"
                    )
                detail["upstream_model"] = UPSTREAM_MODEL
                detail["proxy_alias"] = smoke.PROXY_ALIAS

                relay_source = ROOT / "src" / "advisorai" / "capabilities" / "loopback_relay.py"
                relay_wrapper = ROOT / "scripts" / "loopback_relay.py"
                if not relay_wrapper.is_file() or not relay_source.is_file():
                    raise GeneratorInfrastructureFailure(
                        "loopback_relay_missing:scripts_or_package_source",
                        kind="relay_missing",
                    )
                (sandbox_dir / "loopback_relay.py").write_text(
                    relay_source.read_text(encoding="utf-8"), encoding="utf-8"
                )
                proxy_uds_path = _RELAY_CORE.make_short_uds_path()
                relay_log_path = trial_work / "relay.log"

                def _spawn_relay() -> subprocess.Popen[str]:
                    with relay_log_path.open("a", encoding="utf-8") as relay_log:
                        return subprocess.Popen(
                            [
                                sys.executable,
                                "-u",
                                str(relay_wrapper),
                                "--uds",
                                str(proxy_uds_path),
                                "--tcp-host",
                                "127.0.0.1",
                                "--tcp-port",
                                str(port),
                            ],
                            stdout=relay_log,
                            stderr=subprocess.STDOUT,
                            text=True,
                            env=_RELAY_CORE.build_relay_child_env(),
                        )

                relay_proc = _start_relay_with_retry(
                    spawn=_spawn_relay, uds_path=proxy_uds_path, log_path=relay_log_path
                )
                detail["uds_relay"] = {
                    "via_unix_socket": True,
                    "socket_name": proxy_uds_path.name,
                    "socket_path_bytes": len(str(proxy_uds_path).encode()),
                }

                child_env = {
                    "HOME": "/sandbox/hermes-home",
                    "HERMES_HOME": "/sandbox/hermes-home",
                    "TMPDIR": "/sandbox/tmp",
                    "PATH": f"{self._hermes_venv}/bin:/usr/bin:/bin",
                    "OPENAI_API_KEY": synthetic_key,
                    "OPENAI_BASE_URL": base_url,
                    "HERMES_MAX_ITERATIONS": "4",
                }
                hermes_argv = [
                    str(self._hermes_venv / "bin" / "hermes"),
                    "-z",
                    full_prompt,
                    "--provider",
                    "custom",
                    "-m",
                    smoke.PROXY_ALIAS,
                    "-t",
                    "file",
                    "--usage-file",
                    "/sandbox/usage.json",
                ]
                sandboxed = smoke.build_bwrap_command(
                    hermes_venv=self._hermes_venv,
                    hermes_clone=self._hermes_clone,
                    sandbox_dir=sandbox_dir,
                    child_env=child_env,
                    inner_argv=hermes_argv,
                    network_mode="isolated",
                    proxy_uds_path=proxy_uds_path,
                    proxy_tcp_port=port,
                )
                detail["bwrap"] = {
                    "network_mode": "isolated",
                    "net_unshared": "--share-net" not in sandboxed,
                    "unshare_flags": [
                        a for a in sandboxed if a.startswith("--unshare")
                    ],
                    "cap_drop_all": "--cap-drop" in sandboxed,
                    "clearenv": "--clearenv" in sandboxed,
                }
                started = time.monotonic()
                timed_out = cap_breached = False
                with subprocess.Popen(
                    sandboxed, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
                ) as proc:
                    while True:
                        observed_now = (
                            proxy_log_path.read_text(encoding="utf-8", errors="ignore").count(
                                "/v1/chat/completions"
                            )
                            if proxy_log_path.is_file()
                            else 0
                        )
                        if observed_now > per_gen_cap:
                            cap_breached = True
                            proc.kill()
                            break
                        if time.monotonic() - started >= gen_wall:
                            timed_out = True
                            proc.kill()
                            break
                        if proc.poll() is not None:
                            break
                        time.sleep(0.5)
                    try:
                        stdout, stderr = proc.communicate(timeout=30)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        stdout, stderr = proc.communicate()
                detail["hermes_elapsed_seconds"] = round(time.monotonic() - started, 3)
                detail["hermes_exit_code"] = proc.returncode
                detail["hermes_timed_out"] = timed_out
                detail["upstream_cap_breached"] = cap_breached

                def _scrub(text: str) -> str:
                    for v in self._real_values:
                        text = text.replace(v, "<redacted>")
                    return text[-800:]

                detail["hermes_stdout_tail"] = _scrub(stdout or "")
                detail["hermes_stderr_tail"] = _scrub(stderr or "")
            observed = proxy_log_path.read_text(encoding="utf-8", errors="ignore").count(
                "/v1/chat/completions"
            )
            self.calls_observed_total += observed
            detail["observed_upstream_calls"] = observed
            usage: dict[str, object] = {}
            usage_path = sandbox_dir / "usage.json"
            if usage_path.is_file():
                try:
                    usage = json.loads(usage_path.read_text(encoding="utf-8"))
                except ValueError:
                    usage = {}
            detail["usage"] = {
                k: usage.get(k)
                for k in (
                    "api_calls",
                    "input_tokens",
                    "output_tokens",
                    "total_tokens",
                    "estimated_cost_usd",
                    "cost_status",
                    "model",
                    "completed",
                    "failed",
                )
            }
            if timed_out:
                raise RuntimeError("hermes_wall_time_budget_exceeded")
            if cap_breached:
                raise RuntimeError("upstream_call_cap_breached")
            artifact = sandbox_dir / "candidate.py"
            if not artifact.is_file():
                raise ArtifactMissingError(
                    missing=("candidate_file",),
                    exit_code=proc.returncode,
                    completed=usage.get("completed"),
                )
            code = artifact.read_text(encoding="utf-8")
            detail["artifact_sha256"] = hashlib.sha256(code.encode()).hexdigest()
            contract_missing = validate_candidate_contract(code)
            if contract_missing:
                raise CandidateContractError(missing=contract_missing)
            validate_candidate_code(code)  # AST only; execution stays in loop bwrap
            detail["status"] = "completed"
        except BaseException as exc:
            detail["status"] = "failed"
            detail["failure_type"] = type(exc).__name__
            _msg = str(exc)
            for _v in self._real_values:
                if _v:
                    _msg = _msg.replace(_v, "<redacted>")
            detail["failure_message"] = _msg[:300]
            if relay_log_path is not None and relay_log_path.is_file():
                _tail = relay_log_path.read_text(encoding="utf-8", errors="ignore")[-800:]
                for _v in self._real_values:
                    if _v:
                        _tail = _tail.replace(_v, "<redacted>")
                detail["relay_log_tail"] = _tail
            raise
        finally:
            for proc in (relay_proc, proxy_proc):
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=15)
            if proxy_uds_path is not None:
                shutil.rmtree(proxy_uds_path.parent, ignore_errors=True)
            self.details.append(detail)
        self.codes[context.trial_index] = code
        family_match = _FAMILY_RE.search(code)
        hypothesis_match = _HYPOTHESIS_RE.search(code)
        family = (
            family_match.group(1).strip()[:80] if family_match else "hermes-unspecified"
        )
        summary = (
            hypothesis_match.group(1).strip()[:200]
            if hypothesis_match
            else f"hermes trial {context.trial_index}"
        )
        return CandidateProposal(
            hypothesis_summary=summary,
            code=code,
            family=family,
            calls_used=max(1, int(detail["observed_upstream_calls"])),  # type: ignore[arg-type]
        )


def _registry_counts(registry: ResearchRegistry) -> dict[str, object]:
    counts: dict[str, object] = {}
    for record_type in ("factor", "experiment", "validation", "promotion"):
        try:
            counts[record_type] = registry.count(record_type)
        except Exception as exc:
            counts[record_type] = f"error:{type(exc).__name__}:{exc}"[:200]
    return counts


def _arm_measurement(result, codes, details_by_index=None) -> dict[str, object]:
    records = result.records
    details_by_index = details_by_index or {}
    trials_attempted = len(records)
    evaluated = sum(1 for r in records if r.metrics is not None)
    taxonomy_counts: dict[str, int] = {}
    per_trial_taxonomy = []
    for r in records:
        category = classify_failure(
            verdict=r.verdict,
            metrics=r.metrics,
            reasons=r.reasons,
            detail=details_by_index.get(r.trial_index),
        )
        per_trial_taxonomy.append(
            {"trial_index": r.trial_index, "category": category}
        )
        taxonomy_counts[category] = taxonomy_counts.get(category, 0) + 1
    distinct_hypotheses = {
        " ".join(r.hypothesis_summary.strip().lower().split())
        for r in records
        if r.family != "generator_error" and r.hypothesis_summary.strip()
    }
    distinct_codes = {
        r.code_sha256 for r in records if r.code_sha256 != _CRASH_PLACEHOLDER_SHA256
    }
    ics = [
        (float(r.metrics["mean_ic"]), r.trial_index)
        for r in records
        if r.metrics is not None and r.metrics.get("mean_ic") is not None
    ]
    turnovers = [
        float(r.metrics["one_way_turnover"])
        for r in records
        if r.metrics is not None and r.metrics.get("one_way_turnover") is not None
    ]
    drawdowns = [
        float(r.metrics["pooled_max_drawdown_pct"])
        for r in records
        if r.metrics is not None and r.metrics.get("pooled_max_drawdown_pct") is not None
    ]
    return {
        "trials_attempted": trials_attempted,
        "evaluated_trials": evaluated,
        "evaluated_rate": round(evaluated / trials_attempted, 4) if trials_attempted else None,
        "keeps": sum(1 for r in records if r.verdict == "keep"),
        "distinct_hypotheses": len(distinct_hypotheses),
        "distinct_candidate_code_sha256": len(distinct_codes),
        "failure_taxonomy_counts": taxonomy_counts,
        "per_trial_taxonomy": per_trial_taxonomy,
        "best_ic": max(ics)[0] if ics else None,
        "best_trial_index": max(ics)[1] if ics else None,
        "mean_one_way_turnover_evaluated": (
            sum(turnovers) / len(turnovers) if turnovers else None
        ),
        "worst_max_drawdown_pct_evaluated": min(drawdowns) if drawdowns else None,
        "codes_by_trial_sha256": {
            str(i): hashlib.sha256(c.encode()).hexdigest() for i, c in sorted(codes.items())
        },
    }


def _regime_metrics(code: str, bars: BarsData, spec: CampaignSpec) -> dict[str, object]:
    """Recompute identical scores (spawn v2 path) and evaluate regime
    subsets with the same frozen ``evaluate_scores``. Returns full-span
    metrics (cross-check vs the bwrap trial record) + regime splits."""
    scores = evaluate_candidate_code(code, bars, spec, sandbox_mode="subprocess")
    full = evaluate_scores(scores, bars, spec)
    regimes: dict[str, object] = {}
    for name, years in REGIMES:
        rm = evaluate_scores(scores, bars, replace(spec, dev_years=years))
        regimes[name] = {
            k: rm.get(k)
            for k in (
                "mean_ic",
                "pooled_net_pct",
                "ew_net_pct",
                "one_way_turnover",
                "pooled_max_drawdown_pct",
                "fold_wins_vs_ew",
                "n_folds",
                "n_intervals",
            )
        }
        regimes[name]["years"] = list(years)
    return {
        "full_reevaluated_mean_ic": full.get("mean_ic"),
        "full_reevaluated_pooled_net_pct": full.get("pooled_net_pct"),
        "regimes": regimes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider-root",
        type=Path,
        default=Path("/home/maaro/omp-campaign3-data/qlib-universe"),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "docs/evidence/qlib-universe-manifest-rebuilt-2026-12-13.json",
    )
    parser.add_argument(
        "--secrets-path",
        type=Path,
        default=Path("/mnt/c/projects/advisorai-v3/secrets.env"),
    )
    parser.add_argument(
        "--hermes-venv",
        type=Path,
        default=Path("/home/maaro/omp-campaign3-data/hermes-smoke-venv"),
    )
    parser.add_argument(
        "--litellm-venv",
        type=Path,
        default=Path("/home/maaro/omp-campaign3-data/litellm-proxy-venv"),
    )
    parser.add_argument(
        "--hermes-clone",
        type=Path,
        default=Path.home() / "advisorai-external" / "hermes-agent",
    )
    parser.add_argument(
        "--work-dir", type=Path, default=ROOT / "var" / "research-campaign3"
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/evidence/autoresearch-campaign3-2026-12-13.json",
    )
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_CAMPAIGN3") != "1":
        print("refused: set ADVISORAI_RUN_CAMPAIGN3=1 to run campaign 3")
        return 2
    for name, path in (
        ("hermes_venv", args.hermes_venv),
        ("litellm_venv", args.litellm_venv),
        ("hermes_clone", args.hermes_clone),
        ("provider_root", args.provider_root),
        ("manifest", args.manifest),
    ):
        if not path.is_dir() and not path.is_file():
            print(f"refused: {name} missing: {path}")
            return 2
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    prereg_in_head = (
        subprocess.run(
            ["git", "cat-file", "-e", f"HEAD:{PREREG_PATH}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).returncode
        == 0
    )
    if not prereg_in_head:
        print("refused: preregistration not in HEAD (prereg must predate trials)")
        return 2
    # Frozen Arm A codes must be contract-valid before any trial runs.
    for _family, _hyp, _code in ARM_A_SPECS:
        if validate_candidate_contract(_code):
            print(f"refused: Arm A spec contract-invalid: {_family}")
            return 2
        validate_candidate_code(_code)
    if len(ARM_A_SPECS) > 6:
        print("refused: Arm A exceeds 6 specs")
        return 2

    def _spec(campaign_id: str, families: tuple[str, ...], trials: int) -> CampaignSpec:
        return CampaignSpec(
            campaign_id=campaign_id,
            hypothesis_families=families,
            trial_budget=trials,
            call_budget=CAMPAIGN_CALL_CAP,
            wall_budget_seconds=1800.0,
            ic_min=0.03,
            ic_tightening_per_trial=0.001,
            min_delta=0.005,
            min_fold_wins=4,
            dev_years=tuple(range(2016, 2023)),
            window_end="2022-12-31",
            seeds=(12345,),
            top_k=20,
            trial_timeout_seconds=300.0,
            incumbent_name="mom12_1",
            feature_contract_version=2,
        )

    spec_a = _spec("campaign3-armA-2026-12-13", HYPOTHESIS_FAMILIES_A, 6)
    spec_b = _spec("campaign3-armB-2026-12-13", HYPOTHESIS_FAMILIES_B, 12)

    from advisorai.research.autoresearch import _load_baselines

    baselines = _load_baselines()
    manifest = baselines.exp.verify_provider_manifest(args.provider_root, args.manifest)
    manifest_sha256 = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
    bars = BarsData.from_provider(args.provider_root, window_end=spec_a.window_end)
    assert bars.max_date is not None and bars.max_date <= spec_a.window_end
    if not bars.volumes:
        print("refused: provider carries no volume series (v2 cannot run)")
        return 2

    incumbent = evaluate_incumbent(bars, spec_a)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    registry = ResearchRegistry(args.work_dir / "research-registry.sqlite3")
    counts_before = _registry_counts(registry)
    started_wall = time.monotonic()

    # ---- Arm A: deterministic, no LLM -------------------------------------
    gen_a = DeterministicGenerator(ARM_A_SPECS)
    result_a = run_campaign(
        spec_a,
        gen_a,
        bars,
        incumbent_metrics=incumbent,
        registry=registry,
        log_path=args.work_dir / "campaign3-armA.jsonl",
        sandbox_mode="bwrap",
        hermes_venv=args.hermes_venv,
        hermes_clone=args.hermes_clone,
        sandbox_work=args.work_dir / "eval-sandbox-work",
    )
    counts_after_a = _registry_counts(registry)

    # ---- Arm B: Hermes v2 ---------------------------------------------------
    started_b = time.monotonic()
    gen_b = IsolatedHermesGeneratorV2(
        work_root=args.work_dir / "generation-armB",
        secrets_path=args.secrets_path,
        hermes_venv=args.hermes_venv,
        litellm_venv=args.litellm_venv,
        hermes_clone=args.hermes_clone,
        deadline_monotonic=started_b + spec_b.wall_budget_seconds,
    )
    result_b = run_campaign(
        spec_b,
        gen_b,
        bars,
        incumbent_metrics=incumbent,
        registry=registry,
        log_path=args.work_dir / "campaign3-armB.jsonl",
        sandbox_mode="bwrap",
        hermes_venv=args.hermes_venv,
        hermes_clone=args.hermes_clone,
        sandbox_work=args.work_dir / "eval-sandbox-work",
    )
    counts_after_b = _registry_counts(registry)

    def _jsonl_lines(name: str) -> int:
        path = args.work_dir / name
        return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0

    details_by_index = {int(d["trial_index"]): d for d in gen_b.details}
    numeric_costs = [
        float(d["usage"]["estimated_cost_usd"])  # type: ignore[arg-type]
        for d in gen_b.details
        if isinstance((d.get("usage") or {}).get("estimated_cost_usd"), (int, float))
    ]

    # Regime splits + exact/cross-check re-evaluation (spawn v2 scores are
    # mathematically identical to the bwrap scores for pure candidates).
    reeval: dict[str, dict[str, object]] = {"armA": {}, "armB": {}}
    for arm, result, spec, codes in (
        ("armA", result_a, spec_a, gen_a.codes),
        ("armB", result_b, spec_b, gen_b.codes),
    ):
        for record in result.records:
            if record.metrics is None or record.trial_index not in codes:
                continue
            try:
                rm = _regime_metrics(codes[record.trial_index], bars, spec)
            except Exception as exc:  # recorded, never hidden
                rm = {"error": f"{type(exc).__name__}:{exc}"[:300]}
            recorded_ic = record.metrics.get("mean_ic")
            reeval_ic = rm.get("full_reevaluated_mean_ic")
            rm["reeval_matches_recorded"] = bool(
                recorded_ic is not None
                and reeval_ic is not None
                and abs(float(reeval_ic) - float(recorded_ic)) < 1e-9
            )
            reeval[arm][str(record.trial_index)] = rm

    meas_a = _arm_measurement(result_a, gen_a.codes)
    meas_b = _arm_measurement(result_b, gen_b.codes, details_by_index)
    valid_generations_b = sum(
        1 for d in gen_b.details if d.get("status") == "completed"
    )
    meas_b["valid_generations"] = valid_generations_b
    meas_b["valid_generation_rate"] = (
        round(valid_generations_b / len(result_b.records), 4) if result_b.records else None
    )

    def _spec_dict(spec: CampaignSpec) -> dict[str, object]:
        return {
            "campaign_id": spec.campaign_id,
            "hypothesis_families": list(spec.hypothesis_families),
            "trial_budget": spec.trial_budget,
            "call_budget": spec.call_budget,
            "wall_budget_seconds": spec.wall_budget_seconds,
            "ic_min": spec.ic_min,
            "ic_tightening_per_trial": spec.ic_tightening_per_trial,
            "min_delta": spec.min_delta,
            "min_fold_wins": spec.min_fold_wins,
            "dev_years": list(spec.dev_years),
            "window_end": spec.window_end,
            "incumbent_name": spec.incumbent_name,
            "feature_contract_version": spec.feature_contract_version,
            "trial_timeout_seconds": spec.trial_timeout_seconds,
        }

    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "started_at": datetime.fromtimestamp(
            time.time() - (time.monotonic() - started_wall), UTC
        ).isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "head_at_run_start": head,
        "preregistration": PREREG_PATH,
        "preregistration_in_head_before_trials": prereg_in_head,
        "specs": {"armA": _spec_dict(spec_a), "armB": _spec_dict(spec_b)},
        "provider": {
            "root": str(args.provider_root),
            "manifest": str(args.manifest),
            "manifest_sha256": manifest_sha256,
            "manifest_verified_files": len(manifest.get("provider_files") or {}),
            "bars_max_date": bars.max_date,
            "bars_n_symbols": len(bars.closes),
            "bars_n_volume_symbols": len(bars.volumes),
            "bars_calendar_days": len(bars.calendar),
            "sealed_2023plus": bars.max_date is not None and bars.max_date <= "2022-12-31",
        },
        "incumbent_reevaluated": incumbent,
        "arms": {
            "armA": {
                "stop_reason": result_a.stop_reason,
                "loop_total_calls": result_a.total_calls,
                "observed_upstream_calls": 0,
                "wall_seconds_loop": round(result_a.wall_seconds, 3),
                "promoted": result_a.promoted,
                "final_dev_incumbent": result_a.incumbent,
                "measurement": meas_a,
                "trials": [r.to_dict() for r in result_a.records],
            },
            "armB": {
                "stop_reason": result_b.stop_reason,
                "loop_total_calls": result_b.total_calls,
                "observed_upstream_calls": gen_b.calls_observed_total,
                "observed_calls_by_trial": [
                    d.get("observed_upstream_calls") for d in gen_b.details
                ],
                "wall_seconds_loop": round(result_b.wall_seconds, 3),
                "promoted": result_b.promoted,
                "final_dev_incumbent": result_b.incumbent,
                "generation": {
                    "upstream_model": UPSTREAM_MODEL,
                    "network_mode": "isolated",
                    "per_generation_call_cap": PER_GENERATION_CALL_CAP,
                    "candidate_eval": "loop bwrap v2 no-network runner (fail-closed)",
                    "valid_generations": valid_generations_b,
                    "estimated_cost_usd_numeric_sum": (
                        sum(numeric_costs) if numeric_costs else None
                    ),
                    "cost_statuses": [
                        (d.get("usage") or {}).get("cost_status") for d in gen_b.details
                    ],
                    "models_reported": [
                        (d.get("usage") or {}).get("model") for d in gen_b.details
                    ],
                },
                "infra_stop_detail": (
                    gen_b.details[-1]
                    if result_b.stop_reason == "infrastructure_failed" and gen_b.details
                    else None
                ),
                "measurement": meas_b,
                "trials": [
                    {
                        **record.to_dict(),
                        "generation_detail": details_by_index.get(record.trial_index),
                    }
                    for record in result_b.records
                ],
            },
        },
        "reevaluation_and_regimes": reeval,
        "comparison": {
            "armA_best_ic": meas_a["best_ic"],
            "armB_best_ic": meas_b["best_ic"],
            "armA_evaluated_rate": meas_a["evaluated_rate"],
            "armB_evaluated_rate": meas_b["evaluated_rate"],
            "armA_keeps": meas_a["keeps"],
            "armB_keeps": meas_b["keeps"],
        },
        "persistence": {
            "registry_counts_before": counts_before,
            "registry_counts_after_armA": counts_after_a,
            "registry_counts_after_armB": counts_after_b,
            "jsonl_lines_armA": _jsonl_lines("campaign3-armA.jsonl"),
            "jsonl_lines_armB": _jsonl_lines("campaign3-armB.jsonl"),
            "jsonl_matches_trials_armA": _jsonl_lines("campaign3-armA.jsonl")
            == len(result_a.records),
            "jsonl_matches_trials_armB": _jsonl_lines("campaign3-armB.jsonl")
            == len(result_b.records),
        },
    }
    blob = json.dumps(evidence, sort_keys=True, default=str)
    leaked = any(v and v in blob for v in gen_b._real_values)
    evidence["secret_values_absent_from_records"] = not leaked
    args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_out.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": "completed"
                if (result_a.records or result_b.records) and not leaked
                else "no_trials",
                "armA": {
                    "stop_reason": result_a.stop_reason,
                    "trials": len(result_a.records),
                    "evaluated": meas_a["evaluated_trials"],
                    "best_ic": meas_a["best_ic"],
                    "keeps": meas_a["keeps"],
                },
                "armB": {
                    "stop_reason": result_b.stop_reason,
                    "trials": len(result_b.records),
                    "evaluated": meas_b["evaluated_trials"],
                    "best_ic": meas_b["best_ic"],
                    "keeps": meas_b["keeps"],
                    "loop_total_calls": result_b.total_calls,
                    "observed_upstream_calls": gen_b.calls_observed_total,
                },
                "wall_seconds_total": round(time.monotonic() - started_wall, 3),
                "secret_values_absent_from_records": not leaked,
            },
            sort_keys=True,
        )
    )
    return 0 if (result_a.records or result_b.records) and not leaked else 1


if __name__ == "__main__":
    raise SystemExit(main())
