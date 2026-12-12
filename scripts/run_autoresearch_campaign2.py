"""Autoresearch Campaign 2 executor (preregistered 2026-12-11).

Executes exactly the contract in
``docs/plans/autoresearch-campaign2-preregistration-2026-12-11.md``
(frozen before any trial; refuses to run unless that document is in
HEAD). One bounded campaign through ``advisorai.research.autoresearch``
(#304): Hermes generates candidates, the loop's bwrap no-network runner
evaluates them on dev-truncated (<=2022-12-31) bars, the Research Brain
registry + JSONL are the trial record. No promotion authority exists.

Generation posture is the #303 isolated pattern, NOT the #304
share-net demonstrator wiring (which cannot attest egress denial):
host loopback LiteLLM proxy -> host UDS relay -> bwrap
``--unshare-all`` (no ``--share-net``) -> in-sandbox relay shim ->
Hermes. The real OpenRouter key is resolved (CredentialResolver,
LITELLM scope) into the proxy process only; the sandbox child gets a
synthetic key. Upstream calls are counted as observed
``/v1/chat/completions`` posts in the proxy log: per-generation hard
kill at 5, campaign hard stop at 40 (this generator tracks the
cumulative observed total and exhausts before breaching it; the loop
independently enforces the same budget).

Env gate: refuses unless ``ADVISORAI_RUN_CAMPAIGN2=1``. Never source
``secrets.env`` — the proxy launcher resolves the key itself.

Families (preregistered, priority order): short-term reversal (1-5d),
low-volatility (vol-scaled/reward-to-vol), vol-scaled momentum
refinement (campaign-1 T3 lineage). Liquidity-conditioned momentum is
untestable-by-interface (closes-only ``score``; provider volume is
never loaded or passed) and is deliberately absent from the families.
Keep criteria and budgets are identical to campaign 1.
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
    candidate_contract_text,
    evaluate_incumbent,
    run_campaign,
    validate_candidate_code,
    validate_candidate_contract,
    wait_for_uds_socket,
)
from advisorai.research.registry import ResearchRegistry  # noqa: E402

PREREG_PATH = "docs/plans/autoresearch-campaign2-preregistration-2026-12-11.md"
SCHEMA = "advisorai.autoresearch-campaign2/v1"
PER_GENERATION_CALL_CAP = 5
CAMPAIGN_CALL_CAP = 40
PER_GENERATION_WALL_SECONDS = 300.0
UPSTREAM_MODEL = "openrouter/meta/muse-ember-1.1:free"
RELAY_START_ATTEMPTS = 3
RELAY_START_ATTEMPT_SECONDS = 15.0
HYPOTHESIS_FAMILIES = (
    "short-term reversal (1-5d horizons)",
    "low-volatility (vol-scaled/reward-to-vol ranking)",
    "vol-scaled momentum refinement (T3 lineage)",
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


def classify_failure(
    *,
    verdict: str,
    metrics: dict[str, object] | None,
    reasons: tuple[str, ...],
    detail: dict[str, object] | None,
) -> str:
    """Frozen campaign-2 failure taxonomy (see preregistration).

    Returns one of ``infra``/``contract``/``prompt``/``model`` for a
    non-evaluated trial, ``evaluated`` for a scored keep/discard, or
    ``unclassified`` when no preregistered rule matches (reported,
    never silently bucketed).
    """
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

_INTERFACE_APPENDIX = """

## Candidate interface (exact — overrides "output code only" above)
Use the write_file tool exactly once to write /sandbox/candidate.py
implementing ONE candidate. Use no other tool. Then reply with the
single word done.

score(series, calendar, idx) -> float | None where series maps ISO date
strings to close prices, calendar is the ordered list of ISO date
strings, and idx is the signal-date index into calendar. Higher score
means stronger expected next-period return. Constraints: import math
only; pure function; no I/O, no network, no randomness, no time; return
None on insufficient or invalid data (missing, non-finite, or <= 0
closes). The first two lines of candidate.py must be comments:
# family: <exactly one of the families listed above>
# hypothesis: <one-line hypothesis summary>
""" + "\n" + candidate_contract_text() + "\n"

_FAMILY_RE = re.compile(r"^#\s*family:\s*(.+?)\s*$", re.MULTILINE)
_HYPOTHESIS_RE = re.compile(r"^#\s*hypothesis:\s*(.+?)\s*$", re.MULTILINE)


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
    """Bounded relay startup: fresh process per attempt, stale socket cleared.

    Readiness is a connect probe (``wait_for_uds_socket``), stale cleanup
    is VERIFIED (an unremovable path fails typed-fast instead of spawning
    doomed relays), and the typed failure carries per-attempt exit codes
    plus the relay log tail -- never an opaque ``uds_not_ready`` again.
    Raises ``GeneratorInfrastructureFailure`` (typed campaign-stop;
    consumes no trial) after ``attempts`` bounded waits.
    """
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


class IsolatedHermesGenerator:
    """Campaign-2 Hermes generator: loopback proxy + isolated netns relay.

    ``expected_calls_per_proposal`` is the enforced per-generation
    observed-call cap, so the loop's pre-generation budget check is
    exact for this generator: a generation can never report (or be
    conservatively charged) more than the cap it was hard-killed at.
    """

    expected_calls_per_proposal = PER_GENERATION_CALL_CAP
    requires_bwrap_sandbox = True  # live candidates only via loop bwrap runner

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
        detail: dict[str, object] = {
            "trial_index": context.trial_index,
            "per_generation_cap": per_gen_cap,
            "status": "not_run",
        }
        proxy_proc: subprocess.Popen[str] | None = None
        relay_proc: subprocess.Popen[str] | None = None
        proxy_uds_path: Path | None = None
        relay_log_path: Path | None = None
        try:
            real_key, key_source = smoke._resolve_openrouter_key(self._secrets_path)
            synthetic_key = "sk-campaign2-" + _secrets.token_urlsafe(24)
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

                # Isolated mode (#303): host relay publishes the TCP
                # loopback proxy on one UDS; only that socket and the
                # relay shim cross into the unshared netns.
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
                # Short /tmp socket path: trial_work may exceed the
                # ~107-byte sun_path limit (long worktree names); the
                # socket must never live under it.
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
                    context.prompt + _INTERFACE_APPENDIX,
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
        except Exception as exc:  # recorded, not hidden
            counts[record_type] = f"error:{type(exc).__name__}:{exc}"[:200]
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider-root",
        type=Path,
        default=Path("/tmp/omp-baselines/artifacts/qlib-universe"),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "docs/evidence/qlib-universe-manifest-rebuilt-2026-12-11.json",
    )
    parser.add_argument(
        "--secrets-path",
        type=Path,
        default=Path("/mnt/c/projects/advisorai-v3/secrets.env"),
    )
    parser.add_argument("--hermes-venv", type=Path, default=Path("/tmp/hermes-smoke-venv"))
    parser.add_argument(
        "--litellm-venv", type=Path, default=Path("/tmp/litellm-proxy-venv")
    )
    parser.add_argument(
        "--hermes-clone",
        type=Path,
        default=Path.home() / "advisorai-external" / "hermes-agent",
    )
    parser.add_argument("--work-dir", type=Path, default=ROOT / "var" / "research-campaign2")
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/evidence/autoresearch-campaign2-2026-12-11.json",
    )
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_CAMPAIGN2") != "1":
        print("refused: set ADVISORAI_RUN_CAMPAIGN2=1 to run campaign 2")
        return 2
    for name, path in (
        ("hermes_venv", args.hermes_venv),
        ("litellm_venv", args.litellm_venv),
        ("hermes_clone", args.hermes_clone),
        ("provider_root", args.provider_root),
    ):
        if not path.is_dir():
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

    spec = CampaignSpec(
        campaign_id="campaign2-2026-12-11",
        hypothesis_families=HYPOTHESIS_FAMILIES,
        trial_budget=12,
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
        trial_timeout_seconds=60.0,
        incumbent_name="mom12_1",
    )
    # Fail-closed provider verification before any price is read (#276).
    from advisorai.research.autoresearch import _load_baselines

    baselines = _load_baselines()
    manifest = baselines.exp.verify_provider_manifest(args.provider_root, args.manifest)
    bars = BarsData.from_provider(args.provider_root, window_end=spec.window_end)
    assert bars.max_date is not None and bars.max_date <= spec.window_end

    incumbent = evaluate_incumbent(bars, spec)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    registry = ResearchRegistry(args.work_dir / "research-registry.sqlite3")
    counts_before = _registry_counts(registry)
    started_wall = time.monotonic()
    generator = IsolatedHermesGenerator(
        work_root=args.work_dir / "generation",
        secrets_path=args.secrets_path,
        hermes_venv=args.hermes_venv,
        litellm_venv=args.litellm_venv,
        hermes_clone=args.hermes_clone,
        deadline_monotonic=started_wall + spec.wall_budget_seconds,
    )
    result = run_campaign(
        spec,
        generator,
        bars,
        incumbent_metrics=incumbent,
        registry=registry,
        log_path=args.work_dir / "campaign2.jsonl",
        sandbox_mode="bwrap",
        hermes_venv=args.hermes_venv,
        hermes_clone=args.hermes_clone,
        sandbox_work=args.work_dir / "eval-sandbox-work",
    )
    counts_after = _registry_counts(registry)
    jsonl_path = args.work_dir / "campaign2.jsonl"
    jsonl_lines = (
        len(jsonl_path.read_text(encoding="utf-8").splitlines()) if jsonl_path.is_file() else 0
    )
    details_by_index = {int(d["trial_index"]): d for d in generator.details}
    numeric_costs = [
        float(d["usage"]["estimated_cost_usd"])  # type: ignore[arg-type]
        for d in generator.details
        if isinstance((d.get("usage") or {}).get("estimated_cost_usd"), (int, float))
    ]
    trials_attempted = len(result.records)
    valid_generations = sum(
        1 for d in generator.details if d.get("status") == "completed"
    )
    evaluated_trials = sum(1 for r in result.records if r.metrics is not None)
    per_trial_taxonomy = [
        {
            "trial_index": r.trial_index,
            "category": classify_failure(
                verdict=r.verdict,
                metrics=r.metrics,
                reasons=r.reasons,
                detail=details_by_index.get(r.trial_index),
            ),
        }
        for r in result.records
    ]
    taxonomy_counts: dict[str, int] = {}
    for entry in per_trial_taxonomy:
        taxonomy_counts[entry["category"]] = taxonomy_counts.get(entry["category"], 0) + 1
    distinct_hypotheses = {
        " ".join(r.hypothesis_summary.strip().lower().split())
        for r in result.records
        if r.family != "generator_error" and r.hypothesis_summary.strip()
    }
    distinct_code_shas = {
        r.code_sha256 for r in result.records if r.code_sha256 != _CRASH_PLACEHOLDER_SHA256
    }
    measurement: dict[str, object] = {
        "definition": (
            "valid_generation_rate = completed contract-valid generations / trials "
            "attempted; evaluated_rate = trials with metrics is not None / trials "
            "attempted (preregistered 2026-12-11; campaign-1 reference 3/9 evaluated)"
        ),
        "trials_attempted": trials_attempted,
        "valid_generations": valid_generations,
        "valid_generation_rate": (
            round(valid_generations / trials_attempted, 4) if trials_attempted else None
        ),
        "evaluated_trials": evaluated_trials,
        "evaluated_rate": (
            round(evaluated_trials / trials_attempted, 4) if trials_attempted else None
        ),
        "campaign1_reference": {"trials": 9, "evaluated": 3, "evaluated_rate": round(3 / 9, 4)},
        "evaluated_above_campaign1_count": evaluated_trials > 3,
        "distinct_hypotheses": len(distinct_hypotheses),
        "distinct_candidate_code_sha256": len(distinct_code_shas),
        "failure_taxonomy_counts": taxonomy_counts,
        "per_trial_taxonomy": per_trial_taxonomy,
        "infra_stop_detail": (
            generator.details[-1]
            if result.stop_reason == "infrastructure_failed" and generator.details
            else None
        ),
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
        "spec": {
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
            "incumbent_ic_276_recorded": 0.0179,
        },
        "provider": {
            "root": str(args.provider_root),
            "manifest_verified_files": len(manifest.get("provider_files") or {}),
            "bars_max_date": bars.max_date,
            "bars_n_symbols": len(bars.closes),
            "bars_calendar_days": len(bars.calendar),
            "sealed_2023plus": bars.max_date is not None and bars.max_date <= "2022-12-31",
        },
        "incumbent_reevaluated": incumbent,
        "generation": {
            "upstream_model": UPSTREAM_MODEL,
            "network_mode": "isolated",
            "per_generation_call_cap": PER_GENERATION_CALL_CAP,
            "campaign_call_cap": CAMPAIGN_CALL_CAP,
            "candidate_eval": "loop bwrap no-network runner (fail-closed)",
        },
        "trials": [
            {
                **record.to_dict(),
                "generation_detail": details_by_index.get(record.trial_index),
            }
            for record in result.records
        ],
        "measurement": measurement,
        "campaign_totals": {
            "trials_attempted": len(result.records),
            "stop_reason": result.stop_reason,
            "loop_total_calls": result.total_calls,
            "observed_upstream_calls": generator.calls_observed_total,
            "observed_calls_by_trial": [
                d.get("observed_upstream_calls") for d in generator.details
            ],
            "wall_seconds_loop": round(result.wall_seconds, 3),
            "promoted": result.promoted,
            "estimated_cost_usd_numeric_sum": sum(numeric_costs) if numeric_costs else None,
            "cost_statuses": [
                (d.get("usage") or {}).get("cost_status") for d in generator.details
            ],
            "models_reported": [
                (d.get("usage") or {}).get("model") for d in generator.details
            ],
        },
        "final_dev_incumbent": result.incumbent,
        "persistence": {
            "registry_counts_before": counts_before,
            "registry_counts_after": counts_after,
            "jsonl_lines": jsonl_lines,
            "jsonl_matches_trials": jsonl_lines == len(result.records),
        },
    }
    blob = json.dumps(evidence, sort_keys=True, default=str)
    leaked = any(v and v in blob for v in generator._real_values)
    evidence["secret_values_absent_from_records"] = not leaked
    args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
    args.evidence_out.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": "completed" if result.records else "no_trials",
                "stop_reason": result.stop_reason,
                "trials": len(result.records),
                "loop_total_calls": result.total_calls,
                "observed_upstream_calls": generator.calls_observed_total,
                "wall_seconds": round(result.wall_seconds, 3),
                "promoted": result.promoted,
                "secret_values_absent_from_records": not leaked,
            },
            sort_keys=True,
        )
    )
    return 0 if result.records and not leaked else 1


if __name__ == "__main__":
    raise SystemExit(main())
