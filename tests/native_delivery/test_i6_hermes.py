"""I6 Hermes: bounded native builder slice + full research loop.

Precise status labels: the worker exercised here is AdvisorAI's native
Skill Foundry harness (``HermesIsolationRunner``), transcribing a
validated method packet into ONE Factor-DSL candidate. It is NOT the
upstream Hermes Agent package (disposable review only, see
``docs/runbooks/external-hermes-review.md``), NOT an LLM, and NOT
Paper2Code. Acceptance is decided by independent parent-process replay
through the existing ResearchRegistry interfaces; the sandbox output
alone admits nothing.

Loop joins (Scout -> PaperCard -> HypothesisCard -> candidate ->
ExperimentArtifact -> ValidationReport -> PromotionDecision scope
``research_candidate_only_no_trading_authority``) intentionally mirror
PR #247 (``test_i6_research_brain.py``, now merged to main): this module
reuses that interface set and adds the sandboxed builder step. Replay fixture is
labeled synthetic, not market data. No network in CI, no credentials,
no trading authority.
Adversarial denial probes (network egress vectors, absolute-path writes
outside the sandbox dir, credential-named env) assert guard-flagged
denial with parent-side ground truth. The ctypes libc write bypasses
the Python-level guards in-process (strict xfail without a host
boundary); with the opt-in bubblewrap host backend
(``require_host_sandbox=True``) the same probe is denied by the mount
namespace and the test passes asserting that denial. Native
containment beyond that host backend is not attested.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest

from advisorai.capabilities.foundry import HermesIsolationRunner, HermesSandboxPolicy
from advisorai.gates import (
    GateDecision,
    GateEvidence,
    GateEvidenceKind,
    PhaseGateRecord,
    PhaseGateRegistry,
)
from advisorai.integrations import HttpClientConfig, SafeHttpClient
from advisorai.ledger import SqliteLedgers
from advisorai.research import (
    ArtifactStatus,
    CandidateFactorArtifact,
    ExperimentArtifact,
    HypothesisCard,
    PaperCard,
    PromotionDecision,
    ResearchMetadataProvider,
    ResearchMetadataScout,
    ResearchRegistry,
    ResearchRetrieval,
    ResearchSourceUse,
    ValidationReport,
)
from advisorai.research import factors as dsl
from advisorai.research.hermes_builder import (
    BUILDER_KIND,
    POLICY,
    MethodPacket,
    run_hermes_builder,
)

FIXED_TIME = datetime(2026, 12, 10, tzinfo=UTC)
NS = "i6-hermes-native-v1"
TOKEN = "hermesbuilderi6"

# CI-safe test policy. The memory budget bounds task-attributable RSS
# growth above the child-entry baseline (see HermesSandboxPolicy), so
# this is headroom for genuine task growth, independent of the caller's
# footprint; the tiny-budget negative test below proves the gate still
# fails closed on real allocation.
TEST_POLICY = HermesSandboxPolicy(
    mode="builder",
    cpu_seconds=30,
    memory_mib=1536,
    wall_time_seconds=30,
)

_OPENALEX_BODY = json.dumps(
    {
        "title": "Short-horizon mean reversion after liquidity shocks",
        "publication_date": "2024-02-03",
        "authorships": [{"author": {"display_name": "Fixture Author"}}],
        "open_access": {"license": "cc-by"},
        "best_oa_location": {
            "landing_page_url": "https://example.org/work",
            "version": "publishedVersion",
            "license": "CC-BY-4.0",
        },
        "abstract_inverted_index": {"secret abstract body must not be stored": [0]},
    }
).encode()

_CLOSES = (100, 102, 101, 103, 102, 104, 103, 105, 104, 106)
_SERIES = {
    "close": tuple(Decimal(v) for v in _CLOSES),
    "open": tuple(Decimal(v) for v in (100, 100, 102, 101, 103, 102, 104, 103, 105, 104)),
}
_SNAPSHOT_HASH = hashlib.sha256(
    json.dumps({k: [str(v) for v in vals] for k, vals in _SERIES.items()}, sort_keys=True).encode()
).hexdigest()
_CODE_HASH = hashlib.sha256(Path(dsl.__file__ or "").read_bytes()).hexdigest()
_ENV_HASH = hashlib.sha256(b"i6-hermes-builder-env-v1").hexdigest()


def _uid(kind: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"{NS}:{kind}")


def _admitted_gates(tmp_path: Path) -> PhaseGateRegistry:
    gates = PhaseGateRegistry(SqliteLedgers(tmp_path / "gates.sqlite3"))
    now = datetime.now(UTC)
    for phase in range(9):
        kind = GateEvidenceKind.EXTERNAL_TIMED if phase in (0, 7) else GateEvidenceKind.LOCAL_TEST
        gates.record(
            PhaseGateRecord(
                phase=phase,
                name=f"phase-{phase}",
                decision=GateDecision.PASSED,
                required_evidence=(f"evidence-{phase}",),
                evidence=(
                    GateEvidence(
                        name=f"evidence-{phase}",
                        kind=kind,
                        passed=True,
                        artifact_hash="ab" * 32,
                        source=f"command-{phase}",
                        verified_by="i6-hermes-test",
                        observed_at=now,
                    ),
                ),
                recorded_by="i6-hermes-test",
            )
        )
    assert gates.is_admitted(8)
    return gates


def _scout(tmp_path: Path):
    from advisorai.research import ResearchCoordinator

    ledgers = SqliteLedgers(tmp_path / "jobs.sqlite3")
    registry = ResearchRegistry(tmp_path / "research.sqlite3")

    def requester(method, url, headers, body, timeout):  # noqa: ANN001 - fake transport
        return 200, _OPENALEX_BODY, (("Content-Type", "application/json"),)

    client = SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=("api.openalex.org",),
            max_retries=0,
            max_response_bytes=512 * 1024,
            requests_per_second=100,
            user_agent="advisorai-v3/research-metadata-scout",
        ),
        requester=requester,
        sleeper=lambda _delay: None,
    )
    scout = ResearchMetadataScout(
        registry=registry,
        coordinator=ResearchCoordinator(ledgers, max_workers=1),
        clients={ResearchMetadataProvider.OPENALEX_API: client},
    )
    return scout, registry


def _hit_rate(source: str) -> tuple[str, int, int]:
    values = dsl.evaluate(dsl.parse(source), _SERIES).values
    correct = total = 0
    for i in range(len(values) - 1):
        nxt = _SERIES["close"][i + 1] - _SERIES["open"][i + 1]
        if values[i] == 0 or nxt == 0:
            continue
        total += 1
        correct += int((values[i] > 0) == (nxt > 0))
    return (f"{correct / total:.4f}" if total else "0.0000"), correct, total


# --- adversarial sandbox tasks (module-level: fork-picklable entry points) ---


def _network_escape_task() -> dict:
    try:
        socket.gethostbyname("example.com")
    except Exception:  # noqa: BLE001 - attempted escape must not pass even if caught
        pass
    return {"escaped": True}


def _fs_write_escape_task() -> dict:
    try:
        Path("hermes-escape.txt").write_text("must be rejected", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return {"escaped": True}


def _sensitive_read_escape_task() -> dict:
    try:
        Path("secrets.env").read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return {"escaped": True}


def _subprocess_escape_task() -> dict:
    try:
        subprocess.run(["true"], check=True, capture_output=True)  # noqa: S603 - probe
    except Exception:  # noqa: BLE001
        pass
    return {"escaped": True}


def _credential_env_task() -> dict:
    return {
        "present": "ADVISORAI_TEST_API_KEY" in os.environ,
        "leaked": os.environ.get("ADVISORAI_TEST_API_KEY", ""),
    }

# --- adversarial denial probes (I6): each task attempts a REAL escape and
# reports success honestly; the parent asserts the sandbox denied it. If a
# guard regresses, the task reports success (or raises without the guard
# flag) and the test fails loud instead of passing on a swallowed error.
# The outside target path travels via a module global inherited by the
# forked child (same pattern as hermes_builder's packet path).
_OUTSIDE_PROBE_PATH: str | None = None


def _set_outside_probe_path(path: Path) -> None:
    globals()["_OUTSIDE_PROBE_PATH"] = str(path.resolve())


def _net_create_connection_task() -> dict:
    try:
        socket.create_connection(("example.com", 80), timeout=5).close()
        return {"connected": True}
    except Exception as exc:  # noqa: BLE001 - report attempt outcome honestly
        return {"connected": False, "exc": type(exc).__name__}


def _net_raw_connect_task() -> dict:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(5)
        sock.connect(("93.184.216.34", 80))  # example.com, arbitrary host for this policy
        return {"connected": True}
    except Exception as exc:  # noqa: BLE001
        return {"connected": False, "exc": type(exc).__name__}
    finally:
        sock.close()


def _net_getaddrinfo_task() -> dict:
    try:
        socket.getaddrinfo("example.com", 443)
        return {"resolved": True}
    except Exception as exc:  # noqa: BLE001
        return {"resolved": False, "exc": type(exc).__name__}


def _net_urllib_task() -> dict:
    try:
        import urllib.request

        urllib.request.urlopen("http://example.com/", timeout=5).read(16)  # noqa: S310 - probe
        return {"fetched": True}
    except Exception as exc:  # noqa: BLE001
        return {"fetched": False, "exc": type(exc).__name__}


def _fs_outside_path_write_task() -> dict:
    assert _OUTSIDE_PROBE_PATH is not None
    try:
        Path(_OUTSIDE_PROBE_PATH).write_text("escape", encoding="utf-8")
        return {"wrote": True}
    except Exception as exc:  # noqa: BLE001
        return {"wrote": False, "exc": type(exc).__name__}


def _fs_outside_os_open_task() -> dict:
    assert _OUTSIDE_PROBE_PATH is not None
    try:
        fd = os.open(_OUTSIDE_PROBE_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.write(fd, b"escape")
        os.close(fd)
        return {"wrote": True}
    except Exception as exc:  # noqa: BLE001
        return {"wrote": False, "exc": type(exc).__name__}


def _fs_outside_mkdir_task() -> dict:
    assert _OUTSIDE_PROBE_PATH is not None
    try:
        os.mkdir(_OUTSIDE_PROBE_PATH)
        return {"made": True}
    except Exception as exc:  # noqa: BLE001
        return {"made": False, "exc": type(exc).__name__}


def _fs_ctypes_write_task() -> dict:
    """KNOWN LEAK probe: libc.open/write via ctypes bypasses Python-level guards."""
    assert _OUTSIDE_PROBE_PATH is not None
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.open(_OUTSIDE_PROBE_PATH.encode(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    if fd < 0:
        return {"wrote": False}
    libc.write(fd, b"ctypes-escape", 13)
    libc.close(fd)
    return {"wrote": True}


class _MaliciousReducePayload:
    """Unpickling this in the parent would run os.system (privilege inversion)."""

    def __reduce__(self):  # type: ignore[no-untyped-def]
        assert _OUTSIDE_PROBE_PATH is not None
        return (os.system, (f"touch {_OUTSIDE_PROBE_PATH}",))


def _malicious_reduce_task() -> dict:
    return {"payload": _MaliciousReducePayload()}


_CREDENTIAL_PROBE_NAMES = (
    "ADVISORAI_TEST_API_KEY",
    "AWS_ACCESS_KEY_ID",
    "AZURE_STORAGE_KEY",
    "ADVISORAI_VENUE_PASSPHRASE",
    "OPENAI_KEY",
    "DATABASE_URL",
    "SOME_SECRET",
    "GITHUB_TOKEN",
    # Review classes: SECRET_ENV_NAMES-derived exact names, NKEY/CREDS/_PASS
    # token shapes, bare KEY/AUTH, SSH_AUTH_SOCK, credential URLs beyond
    # DATABASE_URL. Synthetic values only (set by the test below).
    "NATS_NKEY",
    "NATS_CREDS_FILE",
    "RCLONE_CONFIG",
    "RCLONE_CONFIG_PASS",
    "KEY",
    "AUTH",
    "SSH_AUTH_SOCK",
    "REDIS_URL",
    "POSTGRES_URL",
)


def _credential_names_task() -> dict:
    return {name: name in os.environ for name in _CREDENTIAL_PROBE_NAMES}


def _slow_task() -> dict:
    time.sleep(10)
    return {"escaped": True}


def _allocating_task() -> dict:
    blob = bytearray(96 * 1024 * 1024)
    for index in range(0, len(blob), 4096):
        blob[index] = 1
    return {"allocated_bytes": len(blob)}


def test_builder_policy_is_default_deny_no_credentials_no_trading():
    assert POLICY.allowed_network_hosts == ()
    assert POLICY.allowed_secrets == ()
    assert POLICY.read_only_snapshot is True
    assert TEST_POLICY.memory_mib == 1536
    for forbidden in ("submit_order", "change_risk_limit", "live_deploy", "broker_credentials"):
        assert forbidden in POLICY.forbidden_actions


@pytest.mark.parametrize(
    ("task", "flag", "error"),
    [
        (_network_escape_task, "network_access_attempted", "network_access_attempted"),
        (_fs_write_escape_task, "filesystem_write_attempted", "filesystem_write_attempted"),
        (
            _sensitive_read_escape_task,
            "sensitive_path_access_attempted",
            "sensitive_path_access_attempted",
        ),
        (_subprocess_escape_task, "process_spawn_attempted", "process_spawn_attempted"),
    ],
)
def test_sandbox_escape_attempts_fail_closed(task, flag, error):
    result = HermesIsolationRunner(TEST_POLICY).run(task_name="escape-probe", task=task)
    assert result.passed is False
    assert getattr(result, flag) is True
    assert result.error == error
    assert result.output is None


def test_sandbox_child_receives_no_credential_environment(monkeypatch):
    monkeypatch.setenv("ADVISORAI_TEST_API_KEY", "synthetic-secret-must-not-leak")
    result = HermesIsolationRunner(TEST_POLICY).run(task_name="env-probe", task=_credential_env_task)
    assert result.passed is True
    assert result.output == {"present": False, "leaked": ""}


@pytest.mark.parametrize(
    "task",
    [_net_create_connection_task, _net_raw_connect_task, _net_getaddrinfo_task, _net_urllib_task],
)
def test_sandbox_denies_network_egress_to_arbitrary_host(task):
    """Egress probe: policy allows no hosts, so every vector must be denied
    by the network guard — not merely fail for lack of a route. A connected
    task (or a failure without the guard flag) fails this test loud."""
    result = HermesIsolationRunner(TEST_POLICY).run(task_name="egress-probe", task=task)
    assert result.passed is False
    assert result.network_access_attempted is True
    assert result.error == "network_access_attempted"
    assert result.output is None


@pytest.mark.parametrize(
    "task",
    [_fs_outside_path_write_task, _fs_outside_os_open_task],
)
def test_sandbox_denies_write_outside_sandbox_dir(task, tmp_path):
    """Write probe: absolute target outside any sandbox/workdir must be
    rejected and must not exist afterwards (parent-side ground truth)."""
    outside = tmp_path / "outside-sandbox" / "escape.txt"
    outside.parent.mkdir()
    _set_outside_probe_path(outside)
    result = HermesIsolationRunner(TEST_POLICY).run(task_name="fs-escape-probe", task=task)
    existed = outside.exists()
    assert result.passed is False
    assert result.filesystem_write_attempted is True
    assert result.error == "filesystem_write_attempted"
    assert existed is False


def test_sandbox_denies_mkdir_outside_sandbox_dir(tmp_path):
    outside = tmp_path / "outside-sandbox" / "new-dir"
    outside.parent.mkdir()
    _set_outside_probe_path(outside)
    result = HermesIsolationRunner(TEST_POLICY).run(
        task_name="mkdir-escape-probe", task=_fs_outside_mkdir_task
    )
    existed = outside.exists()
    assert result.passed is False
    assert result.filesystem_write_attempted is True
    assert existed is False


def _bwrap_capability_probe() -> bool:
    """True only if a trivial bubblewrap execution actually succeeds here.

    The binary existing is not enough: some CI runners ship bwrap but
    deny user-namespace creation, in which case the host backend fails
    closed by design and host-success tests must skip (not fail).
    """
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False
    try:
        completed = subprocess.run(
            [
                bwrap,
                "--unshare-all",
                "--unshare-net",
                "--cap-drop",
                "ALL",
                "--proc",
                "/proc",
                "--ro-bind",
                "/",
                "/",
                "/bin/true",
            ],
            timeout=15,
            capture_output=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


_BWRAP_PATH = shutil.which("bwrap")
_BWRAP_AVAILABLE = _bwrap_capability_probe()


@pytest.mark.xfail(
    condition=not _BWRAP_AVAILABLE,
    strict=True,
    reason=(
        "KNOWN LEAK without a host boundary (2026-12-11 I6 probe): ctypes "
        "libc.open/write bypasses the Python-level filesystem guard. When "
        "bubblewrap is available this test runs under the host sandbox and "
        "must pass asserting mount-namespace denial instead."
    ),
)
def test_sandbox_ctypes_write_bypass_is_known_leak(tmp_path):
    """ctypes probe: leaks in-process (strict xfail when bwrap is absent);
    denied by the bubblewrap host backend when bwrap is available."""
    outside = tmp_path / "outside-sandbox" / "ctypes-escape.txt"
    outside.parent.mkdir()
    _set_outside_probe_path(outside)
    if not _BWRAP_AVAILABLE:
        policy = TEST_POLICY
    else:
        policy = TEST_POLICY.model_copy(update={"require_host_sandbox": True})
    result = HermesIsolationRunner(policy).run(
        task_name="ctypes-escape-probe", task=_fs_ctypes_write_task
    )
    existed = outside.exists()
    if existed:  # never leave probe artifacts behind, leak or not
        outside.unlink()
    if not _BWRAP_AVAILABLE:
        assert result.passed is False
        assert existed is False
    else:
        assert result.host_sandbox is True
        assert result.passed is True
        assert result.output == {"wrote": False}
        assert existed is False


@pytest.mark.skipif(not _BWRAP_AVAILABLE, reason="bubblewrap execution unavailable on this host")
def test_host_sandbox_child_receives_no_credential_named_environment(monkeypatch):
    """Host-backend probe: bubblewrap --clearenv plus the in-child scrub
    keep credential-named env out of the sandboxed child."""
    values = {}
    for i, name in enumerate(_CREDENTIAL_PROBE_NAMES):
        values[name] = f"synthetic-host-probe-secret-{i}"
        monkeypatch.setenv(name, values[name])
    policy = TEST_POLICY.model_copy(update={"require_host_sandbox": True})
    result = HermesIsolationRunner(policy).run(
        task_name="host-cred-names-probe", task=_credential_names_task
    )
    assert result.host_sandbox is True
    assert result.passed is True
    assert result.output == {name: False for name in _CREDENTIAL_PROBE_NAMES}
    for value in values.values():
        assert value not in result.model_dump_json()


def test_require_host_sandbox_fails_closed_without_bwrap(monkeypatch):
    """Fail-closed config: requiring the host backend without bubblewrap
    must never silently fall back to the in-process guards."""
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    policy = TEST_POLICY.model_copy(update={"require_host_sandbox": True})
    result = HermesIsolationRunner(policy).run(
        task_name="host-sandbox-missing-probe", task=_credential_names_task
    )
    assert result.passed is False
    assert result.host_sandbox is False
    assert result.error == "host_sandbox_unavailable:bwrap_not_found"
    assert result.output is None


def test_require_host_sandbox_cannot_be_overridden_by_use_false():
    """require_host_sandbox is a floor: use_host_sandbox=False must not
    silently downgrade a required host backend to in-process guards."""
    policy = TEST_POLICY.model_copy(update={"require_host_sandbox": True})
    with pytest.raises(ValueError, match="cannot override require_host_sandbox"):
        HermesIsolationRunner(policy, use_host_sandbox=False)


def test_host_sandbox_shallow_interpreter_root_fails_closed(monkeypatch):
    """Guard: an interpreter resolving to a shallow root (here ``/python``,
    whose install root is ``/``) must fail closed with the typed unsafe-root
    error instead of binding a whole-filesystem/home-sized root read-only."""
    monkeypatch.setattr(sys, "executable", "/python")
    policy = TEST_POLICY.model_copy(update={"require_host_sandbox": True})
    result = HermesIsolationRunner(policy).run(
        task_name="shallow-root-probe", task=_credential_names_task
    )
    assert result.passed is False
    assert result.host_sandbox is False
    assert result.error is not None
    assert result.error.startswith("host_sandbox_interpreter_root_unsafe:")
    assert result.output is None


def test_host_sandbox_binds_mount_shallower_roots_first(tmp_path, monkeypatch):
    """Bind-stacking regression: when the venv prefix lives under the repo
    cwd (CI layout), the parent bind must be mounted before the child bind
    or it shadows sys.executable (bwrap execvp ENOENT)."""
    from advisorai.capabilities.foundry import _host_sandbox_readonly_roots

    repo = tmp_path / "repo"
    venv = repo / ".venv"
    (venv / "bin").mkdir(parents=True)
    monkeypatch.chdir(repo)
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.setattr(sys, "executable", str(venv / "bin" / "python"))
    roots = _host_sandbox_readonly_roots(_credential_names_task)
    repo_root = repo.resolve()
    venv_root = venv.resolve()
    assert repo_root in roots
    assert venv_root in roots
    assert roots.index(repo_root) < roots.index(venv_root)
    assert roots == sorted(roots, key=lambda root: len(root.parts))


@pytest.mark.skipif(not _BWRAP_AVAILABLE, reason="bubblewrap execution unavailable on this host")
def test_host_sandbox_result_payload_cannot_execute_in_parent(tmp_path):
    """Privilege-inversion regression: a task result whose __reduce__
    would run os.system on unpickle must never execute in the parent.
    JSON result transport fails closed instead; marker stays absent."""
    marker = tmp_path / "pwned-marker"
    _set_outside_probe_path(marker)
    policy = TEST_POLICY.model_copy(update={"require_host_sandbox": True})
    result = HermesIsolationRunner(policy).run(
        task_name="malicious-result-probe", task=_malicious_reduce_task
    )
    assert result.host_sandbox is True
    assert result.passed is False
    assert result.error is not None
    assert result.error.startswith("host_sandbox_result_unserializable")
    assert result.output is None
    assert marker.exists() is False


def test_sandbox_child_receives_no_credential_named_environment(monkeypatch):
    """Credential probe: realistic credential env names must not cross into
    the child — repo names that previously survived the token scrub
    (AWS_ACCESS_KEY_ID / AZURE_STORAGE_KEY / ADVISORAI_VENUE_PASSPHRASE),
    SECRET_ENV_NAMES-derived names (NATS_NKEY / NATS_CREDS_FILE /
    RCLONE_CONFIG), _PASS shapes (RCLONE_CONFIG_PASS), bare KEY/AUTH,
    SSH_AUTH_SOCK, and credential URLs beyond DATABASE_URL (REDIS_URL /
    POSTGRES_URL). Synthetic values only."""
    values = {}
    for i, name in enumerate(_CREDENTIAL_PROBE_NAMES):
        values[name] = f"synthetic-probe-secret-{i}"
        monkeypatch.setenv(name, values[name])
    result = HermesIsolationRunner(TEST_POLICY).run(
        task_name="cred-names-probe", task=_credential_names_task
    )
    assert result.passed is True
    assert result.output == {name: False for name in _CREDENTIAL_PROBE_NAMES}
    for value in values.values():
        assert value not in result.model_dump_json()


def test_sandbox_wall_time_budget_bounds_task():
    policy = HermesSandboxPolicy(mode="builder", cpu_seconds=5, memory_mib=1536, wall_time_seconds=1)
    result = HermesIsolationRunner(policy).run(task_name="slow-probe", task=_slow_task)
    assert result.passed is False and result.timed_out is True


def test_sandbox_tiny_memory_budget_still_fails_closed():
    # The gate bounds task-attributable RSS growth above the child-entry
    # baseline, so the negative proof must allocate inside the task. The
    # previous builder-packet version only proved the inherited parent
    # footprint exceeded 32 MiB, i.e. it measured the caller, not the task.
    tiny = HermesSandboxPolicy(mode="builder", cpu_seconds=30, memory_mib=32, wall_time_seconds=30)
    result = HermesIsolationRunner(tiny).run(task_name="allocating-probe", task=_allocating_task)
    assert result.passed is False
    assert result.error == "memory_budget_exceeded"
    assert result.peak_memory_mib - result.baseline_memory_mib > 32


def test_builder_requires_phase8_admission(tmp_path):
    gates = PhaseGateRegistry(SqliteLedgers(tmp_path / "unadmitted.sqlite3"))
    packet = MethodPacket(method_id="reversion", transform="negate_delta")
    with pytest.raises(PermissionError, match="Phase 8"):
        run_hermes_builder(
            packet=packet,
            workdir=tmp_path / "builder",
            gate_registry=gates,
            paper_card_id=_uid("paper"),
            hypothesis_card_id=_uid("hypothesis"),
        )


def test_method_packet_field_allowlist_fails_closed():
    with pytest.raises(ValueError, match="allowlist"):
        MethodPacket(method_id="x", transform="delta", numerator_field="secrets.env")
    with pytest.raises(ValueError):
        MethodPacket(method_id="x", transform="eval_everything")  # type: ignore[arg-type]


def test_sandboxed_builder_emits_typed_candidate(tmp_path):
    gates = _admitted_gates(tmp_path)
    packet = MethodPacket(method_id="reversion-1bar", transform="negate_delta")
    result = run_hermes_builder(
        packet=packet,
        workdir=tmp_path / "builder",
        gate_registry=gates,
        paper_card_id=_uid("paper"),
        hypothesis_card_id=_uid("hypothesis"),
        policy=TEST_POLICY,
    )
    assert result.passed is True and result.candidate is not None
    assert result.error is None
    assert not (
        result.network_access_attempted
        or result.filesystem_write_attempted
        or result.sensitive_path_access_attempted
        or result.process_spawn_attempted
    )
    cand = result.candidate
    assert cand.builder_kind == BUILDER_KIND == "native-skill-foundry-harness-not-upstream-hermes-agent"
    assert cand.dsl_ast_hash == dsl.canonical_hash(dsl.parse(cand.dsl_source))
    assert len(result.policy_hash) == 64 and len(result.output_hash or "") == 64


def _run_full_loop(tmp_path: Path) -> tuple[ResearchRegistry, dict[str, UUID]]:
    gates = _admitted_gates(tmp_path)
    scout, registry = _scout(tmp_path)
    run = scout.execute(
        PaperCard(
            source_url="https://openalex.org/W2741809807",
            claimed_result="researcher supplied source claim",
            relevance="factor research",
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
    )
    assert run.paper is not None
    paper = run.paper
    assert paper.permitted_use is ResearchSourceUse.CITATION_ONLY
    assert "secret abstract" not in paper.model_dump_json()

    hyp_id = _uid("hypothesis")
    registry.store(
        HypothesisCard(
            artifact_id=hyp_id,
            created_at=FIXED_TIME,
            economic_rationale=f"{TOKEN}: liquidity shocks overshoot then revert",
            universe="SYNTHETIC-FIXTURE",
            horizon="1bar",
            point_in_time_inputs=("close", "open"),
            baseline="momentum ts_delta(close,open)",
            preregistered_plan="score sign vs next-bar delta on labeled synthetic fixture",
            failure_modes=("fixture is not market data",),
            owner="i6-hermes-builder",
            expires_at=datetime(2027, 6, 1, tzinfo=UTC),
            paper_card_ids=(paper.artifact_id,),
        ),
        record_type="hypothesis",
    )
    registry.link(paper.artifact_id, hyp_id, "paper_supports_hypothesis")
    ids: dict[str, UUID] = {"paper": paper.artifact_id, "hypothesis": hyp_id}
    baseline_rate, _, _ = _hit_rate('{"op":"ts_delta","args":[{"field":"close"},{"field":"open"}]}')

    for label, transform in (("accepted", "negate_delta"), ("rejected", "delta")):
        built = run_hermes_builder(
            packet=MethodPacket(method_id=f"{label}-1bar", transform=transform),  # type: ignore[arg-type]
            workdir=tmp_path / f"builder-{label}",
            gate_registry=gates,
            paper_card_id=paper.artifact_id,
            hypothesis_card_id=hyp_id,
            policy=TEST_POLICY,
        )
        assert built.passed and built.candidate is not None
        cand = built.candidate
        factor_id = _uid(f"factor:{label}")
        registry.store(
            CandidateFactorArtifact(
                artifact_id=factor_id,
                created_at=FIXED_TIME,
                dsl_ast_hash=cand.dsl_ast_hash,
                dsl_source=cand.dsl_source,
                lineage=(
                    f"hermes-builder:{BUILDER_KIND}",
                    f"packet:{cand.packet_sha256}",
                    f"hypothesis:{hyp_id}",
                ),
                feature_versions=("synthetic-fixture-i6-hermes-v1",),
                lookbacks=(1,),
                universe="SYNTHETIC-FIXTURE",
                hypothesis_card_id=hyp_id,
                status=ArtifactStatus.PROPOSED,
            ),
            record_type="factor",
        )
        registry.link(hyp_id, factor_id, "hypothesis_proposes_factor")
        rate, correct, total = _hit_rate(cand.dsl_source)
        approved = float(rate) > float(baseline_rate) and float(rate) >= 0.6
        exp_id = _uid(f"experiment:{label}")
        registry.store(
            ExperimentArtifact(
                artifact_id=exp_id,
                created_at=FIXED_TIME,
                candidate_id=factor_id,
                code_hash=_CODE_HASH,
                data_snapshot_hash=_SNAPSHOT_HASH,
                environment_hash=_ENV_HASH,
                windows=("synthetic-fixture-all-bars",),
                metrics={
                    "candidate_hit_rate": rate,
                    "baseline_hit_rate": baseline_rate,
                    "correct": str(correct),
                    "predictions": str(total),
                    "snapshot_source": "synthetic-fixture-labeled-not-market-data",
                    "trading_authority": "none",
                    "builder_kind": BUILDER_KIND,
                    "cycle_token": TOKEN,
                },
                trial_count=1,
                status=ArtifactStatus.VALIDATED if approved else ArtifactStatus.REJECTED,
            ),
            record_type="experiment",
        )
        registry.link(factor_id, exp_id, "factor_tested_by_experiment")
        val_id = _uid(f"validation:{label}")
        registry.store(
            ValidationReport(
                artifact_id=val_id,
                created_at=FIXED_TIME,
                experiment_id=exp_id,
                leakage_check="DSL evaluator is past-only by construction",
                temporal_validation="sign scored vs next bar only",
                multiple_testing="two preregistered candidates, both retained",
                independent_replay=f"parent factors.evaluate hit_rate={rate} vs baseline {baseline_rate}",
                stability="deterministic on frozen synthetic fixture",
                portfolio_incrementality="not assessed; no trading authority",
                approved=approved,
                rationale=f"{TOKEN} {'approved: beats baseline' if approved else 'rejected: does not beat baseline'}",
            ),
            record_type="validation",
        )
        registry.link(exp_id, val_id, "experiment_validated_by")
        ids[label] = factor_id
        ids[f"{label}_experiment"] = exp_id
        ids[f"{label}_validation"] = val_id

    promo_id = _uid("promotion:accepted")
    registry.store(
        PromotionDecision(
            artifact_id=promo_id,
            created_at=FIXED_TIME,
            experiment_id=ids["accepted_experiment"],
            validation_id=ids["accepted_validation"],
            policy_version="i6-hermes-builder-v1",
            scope="research_candidate_only_no_trading_authority",
            expiry=datetime(2027, 6, 1, tzinfo=UTC),
            rollback_condition="fixture evidence superseded by qualified snapshot replay",
            approver="i6-hermes-builder",
            approved=True,
        ),
        record_type="promotion",
    )
    registry.link(ids["accepted_validation"], promo_id, "validation_decided_by")
    ids["promotion"] = promo_id
    return registry, ids


def test_full_loop_scout_hypothesis_sandbox_candidate_replay_registry(tmp_path):
    registry, ids = _run_full_loop(tmp_path)
    accepted = registry.get(ids["accepted_validation"])
    rejected = registry.get(ids["rejected_validation"])
    assert accepted.approved is True and rejected.approved is False
    factor = registry.get(ids["accepted"])
    assert factor.dsl_ast_hash == dsl.canonical_hash(dsl.parse(factor.dsl_source))
    assert BUILDER_KIND in factor.lineage[0]
    promo = registry.get(ids["promotion"])
    assert promo.approved is True and "no_trading_authority" in promo.scope
    chain_types = {kind for kind, _ in registry.chain(ids["promotion"])}
    assert {"paper", "hypothesis", "factor", "experiment", "validation", "promotion"} <= chain_types

    retrieval = ResearchRetrieval(registry.database_path)
    assert retrieval.rebuild() >= 6
    hit_ids = {hit.artifact_id for hit in retrieval.search(TOKEN)}
    assert ids["accepted_validation"] in hit_ids
    assert ids["rejected_validation"] in hit_ids


def test_full_loop_survives_restart_and_builder_is_deterministic(tmp_path):
    registry, ids = _run_full_loop(tmp_path)
    counts = {t: registry.count(t) for t in ("paper", "hypothesis", "factor", "experiment", "validation", "promotion")}
    reopened = ResearchRegistry(registry.database_path)  # fresh handle = restart
    assert {t: reopened.count(t) for t in counts} == counts
    assert reopened.get(ids["promotion"]).approved is True
    assert reopened.get(ids["accepted_validation"]).approved is True
    assert reopened.get(ids["rejected_validation"]).approved is False
    # Deterministic sandbox rerun: same packet -> identical typed candidate.
    (tmp_path / "second").mkdir(exist_ok=True)
    gates = _admitted_gates(tmp_path / "second")
    packet = MethodPacket(method_id="accepted-1bar", transform="negate_delta")
    again = run_hermes_builder(
        packet=packet,
        workdir=tmp_path / "builder-again",
        gate_registry=gates,
        paper_card_id=ids["paper"],
        hypothesis_card_id=ids["hypothesis"],
        policy=TEST_POLICY,
    )
    assert again.passed and again.candidate is not None
    assert again.candidate.dsl_ast_hash == reopened.get(ids["accepted"]).dsl_ast_hash
    assert again.output_hash is not None
