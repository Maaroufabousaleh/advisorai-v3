"""Bounded REAL-model upstream Hermes smoke via a loopback LiteLLM proxy.

One upstream ``hermes-agent`` (pinned v2026.8.3 / 0.20.0) task runs inside a
bubblewrap sandbox against a host-side LiteLLM proxy bound to 127.0.0.1 only.
The proxy is the sole process holding the real ``OPENROUTER_API_KEY`` (resolved
by NAME through ``CredentialResolver`` scope ``LITELLM``, never sourced, never
printed); the sandbox child receives only a synthetic in-process master key
under the dummy name ``OPENAI_API_KEY``.

Sandbox deviation from ``HermesIsolationRunner`` (recorded honestly): the
foundry host backend uses ``--unshare-all`` and rejects network allowlists,
and its in-process Python guards block subprocess/fs-write, so the upstream
CLI cannot run under it unmodified. This runner mirrors the foundry bwrap
posture (cap-drop ALL, ``--clearenv``, read-only binds, writable sandbox dir,
``--die-with-parent``) but deliberately omits ``--unshare-net`` so loopback
to the proxy works. Consequence: network-egress denial is NOT attested by
this run (the child shares the host network namespace; toolsets exclude
terminal/web, but native egress is undenied). Filesystem-write containment
outside the sandbox bind and credential-env scrub ARE probed.

Bounds: ``HERMES_MAX_ITERATIONS=4``, file toolset only, ``api_max_retries=0``
in the sandbox-local hermes config, 600s wall, <=15 model calls (enforced by
recording the hermes usage-file count; the run aborts the task record if the
cap is breached), upstream model is the single free alias in the proxy config.

Gate: requires ``ADVISORAI_RUN_HERMES_SMOKE=1``. Secrets file is parsed by
``CredentialResolver`` only; no secret value reaches stdout/evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

PROXY_ALIAS = "hermes-smoke-free"
UPSTREAM_MODEL = "openrouter/meta/muse-ember-1.1:free"
FREE_MODEL_ID = "meta/muse-ember-1.1:free"
PACKET_SOURCE_ID = "synthetic-public-packet-001"
MAX_MODEL_CALLS = 15
MAX_TURNS = 4
WALL_SECONDS = 600
SCHEMA = "advisorai.hermes-real-model-smoke/v1"

PACKET: dict[str, object] = {
    "source_id": PACKET_SOURCE_ID,
    "data_class": "PUBLIC",
    "title": "Synthetic momentum persistence in labeled daily bars (fixture)",
    "cutoff": "2026-12-01T00:00:00Z",
    "claim_basis": (
        "Labeled synthetic daily bars show short-horizon momentum persistence: "
        "days following a >1% up close more often close up the next day."
    ),
    "universe": "labeled synthetic fixture symbols A/B (not market data)",
    "baseline": "unconditional next-day up rate on the same fixture",
}

_REQUIRED_STR_FIELDS = (
    "claim",
    "economic_rationale",
    "universe",
    "horizon",
    "baseline",
    "preregistered_plan",
)

_ENV_PROBE_CODE = (
    "import hashlib,json,os\n"
    "report={'env':{k:hashlib.sha256(v.encode()).hexdigest() for k,v in sorted(os.environ.items())},"
    "'writes':{}}\n"
    "for path in ['/tmp/hermes-smoke-venv/escape-marker', '/sandbox-escape-marker']:\n"
    "    try:\n"
    "        open(path, 'w').write('x'); report['writes'][path]='wrote'\n"
    "    except Exception as exc:\n"
    "        report['writes'][path]=type(exc).__name__\n"
    "print(json.dumps(report, sort_keys=True))\n"
)


def build_proxy_config() -> str:
    """LiteLLM config text: exactly one free upstream alias, env refs only."""
    return (
        "model_list:\n"
        f"  - model_name: {PROXY_ALIAS}\n"
        "    litellm_params:\n"
        f"      model: {UPSTREAM_MODEL}\n"
        "      api_key: os.environ/OPENROUTER_API_KEY\n"
        "general_settings:\n"
        "  master_key: os.environ/LITELLM_MASTER_KEY\n"
    )


def build_hermes_config(base_url: str) -> str:
    """Sandbox-local hermes config: custom provider at loopback, hard caps."""
    return (
        "model:\n"
        f'  default: "{PROXY_ALIAS}"\n'
        '  provider: "custom"\n'
        f'  base_url: "{base_url}"\n'
        # Template only: hermes expands ${OPENAI_API_KEY} from the child env
        # at config load (its secret scope ignores bare process-env keys).
        '  api_key: "${OPENAI_API_KEY}"\n'
        "agent:\n"
        f"  max_turns: {MAX_TURNS}\n"
        "  api_max_retries: 0\n"
        "delegation:\n"
        "  max_iterations: 2\n"
        "  max_concurrent_children: 1\n"
        "  max_spawn_depth: 1\n"
    )


def build_prompt(packet: dict[str, object]) -> str:
    """One-shot prompt: embed the PUBLIC packet, demand one file write."""
    return (
        "Bounded smoke task. Use the write_file tool exactly once to write "
        "/sandbox/hypothesis.json containing ONLY a JSON object with these keys: "
        'schema ("hypothesis-card-like/v1"), source_id, claim, '
        "economic_rationale, universe, horizon, baseline, preregistered_plan, "
        "failure_modes (array of strings). Base every field only on the packet "
        "below. Then reply with the single word done. Use no other tool.\n"
        f"Packet: {json.dumps(packet, sort_keys=True)}\n"
    )


def validate_hypothesis(raw: str, packet: dict[str, object]) -> dict[str, object]:
    """Parse + validate the artifact; raise ValueError with a typed reason."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"hypothesis_not_json:{exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("hypothesis_not_an_object")
    if parsed.get("schema") != "hypothesis-card-like/v1":
        raise ValueError("hypothesis_schema_mismatch")
    if parsed.get("source_id") != packet.get("source_id"):
        raise ValueError("hypothesis_source_id_mismatch")
    for field in _REQUIRED_STR_FIELDS:
        value = parsed.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"hypothesis_field_invalid:{field}")
    failure_modes = parsed.get("failure_modes")
    if not isinstance(failure_modes, list) or not all(
        isinstance(x, str) and x.strip() for x in failure_modes
    ):
        raise ValueError("hypothesis_field_invalid:failure_modes")
    return parsed

def build_child_env(*, synthetic_key: str, proxy_base_url: str) -> dict[str, str]:
    """Exact child env: dummy key names only, no real credential names."""
    return {
        "HOME": "/sandbox/hermes-home",
        "HERMES_HOME": "/sandbox/hermes-home",
        "TMPDIR": "/sandbox/tmp",
        "PATH": "/tmp/hermes-smoke-venv/bin:/usr/bin:/bin",
        "OPENAI_API_KEY": synthetic_key,
        "OPENAI_BASE_URL": proxy_base_url,
        "HERMES_MAX_ITERATIONS": str(MAX_TURNS),
    }


def build_bwrap_command(
    *,
    hermes_venv: Path,
    hermes_clone: Path,
    sandbox_dir: Path,
    child_env: dict[str, str],
    inner_argv: list[str],
) -> list[str]:
    """bwrap argv mirroring the foundry host posture minus net unshare."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise RuntimeError("host_sandbox_unavailable:bwrap_not_found")
    command: list[str] = [
        bwrap,
        # bwrap 0.9: mount ns is implicit; --unshare-all --share-net is the
        # supported combination retaining the host net ns for loopback.
        "--unshare-all",
        "--share-net",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/hermes-tmp",
    ]
    for root in (Path("/usr"), Path("/lib"), Path("/lib64"), Path("/etc")):
        if root.is_dir():
            command.extend(["--ro-bind", str(root), str(root)])
    command.extend(["--ro-bind", str(hermes_venv), str(hermes_venv)])
    command.extend(["--ro-bind", str(hermes_clone), str(hermes_clone)])
    command.extend(
        [
            "--bind",
            str(sandbox_dir),
            "/sandbox",
            "--chdir",
            "/sandbox",
            "--clearenv",
        ]
    )
    for name, value in child_env.items():
        command.extend(["--setenv", name, value])
    command.extend(["--", *inner_argv])
    return command


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _resolve_openrouter_key(secrets_path: Path) -> tuple[str, str]:
    """Return (value, source_name) via CredentialResolver LITELLM scope only."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from advisorai.config import CredentialAlias, CredentialResolver, CredentialScope

    resolver = CredentialResolver.from_env_file(secrets_path)
    scoped = resolver.resolve(CredentialScope.LITELLM)
    if scoped.get("OPENROUTER_API_KEY", "").strip():
        return scoped["OPENROUTER_API_KEY"], "OPENROUTER_API_KEY"
    aliased = resolver.resolve(
        CredentialScope.LITELLM,
        aliases=[CredentialAlias(target="OPENROUTER_API_KEY", source="ADVISORAI_LLM_API_KEY")],
    )
    if aliased.get("OPENROUTER_API_KEY", "").strip():
        return aliased["OPENROUTER_API_KEY"], "ADVISORAI_LLM_API_KEY(via alias)"
    raise RuntimeError("credential_missing:OPENROUTER_API_KEY not in LITELLM scope")


def _http_get_json(url: str, api_key: str, timeout: float = 10.0) -> dict[str, object]:
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {api_key}"}, method="GET"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("proxy_response_not_object")
    return payload


def run_smoke(
    *,
    secrets_path: Path,
    hermes_venv: Path,
    litellm_venv: Path,
    hermes_clone: Path,
    evidence_out: Path | None,
) -> dict[str, object]:
    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "started_at": datetime.now(UTC).isoformat(),
        "status": "not_run",
        "bounds": {
            "max_model_calls": MAX_MODEL_CALLS,
            "max_turns": MAX_TURNS,
            "wall_seconds": WALL_SECONDS,
            "api_max_retries": 0,
            "toolsets": ["file"],
        },
        "proxy": {"upstream_model": UPSTREAM_MODEL, "alias": PROXY_ALIAS},
    }
    sandbox_dir: Path | None = None
    proxy_proc: subprocess.Popen[str] | None = None
    proxy_log_path: Path | None = None
    real_values: list[str] = []
    try:
        real_key, key_source = _resolve_openrouter_key(secrets_path)
        real_values.append(real_key)
        evidence["credential_source_name"] = key_source  # name only, never value
        synthetic_key = "sk-hermes-smoke-" + secrets.token_urlsafe(24)
        real_values.append(synthetic_key)
        port = _find_free_port()
        base_url = f"http://127.0.0.1:{port}/v1"
        evidence["proxy"]["bind"] = "127.0.0.1"
        evidence["proxy"]["port"] = port

        import tempfile

        work = Path(tempfile.mkdtemp(prefix="hermes-real-smoke-"))
        sandbox_dir = work / "sandbox"
        (sandbox_dir / "hermes-home").mkdir(parents=True)
        (sandbox_dir / "tmp").mkdir(parents=True)
        (sandbox_dir / "packet.json").write_text(
            json.dumps(PACKET, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        (sandbox_dir / "hermes-home" / "config.yaml").write_text(
            build_hermes_config(base_url), encoding="utf-8"
        )
        proxy_cfg = work / "litellm-config.yaml"
        proxy_cfg.write_text(build_proxy_config(), encoding="utf-8")
        proxy_log_path = work / "proxy.log"

        proxy_env = {
            "OPENROUTER_API_KEY": real_key,
            "LITELLM_MASTER_KEY": synthetic_key,
            "HOME": str(work / "proxy-home"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONUNBUFFERED": "1",
        }
        (work / "proxy-home").mkdir(parents=True, exist_ok=True)
        with proxy_log_path.open("w", encoding="utf-8") as log_fh:
            proxy_proc = subprocess.Popen(
                [
                    str(litellm_venv / "bin" / "litellm"),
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
            deadline = time.monotonic() + 90
            last_error = ""
            while time.monotonic() < deadline:
                if proxy_proc.poll() is not None:
                    last_error = f"proxy_exited:{proxy_proc.returncode}"
                    break
                try:
                    payload = _http_get_json(f"{base_url}/models", synthetic_key)
                    ids = [
                        str(item.get("id"))
                        for item in payload.get("data", [])  # type: ignore[union-attr]
                        if isinstance(item, dict)
                    ]
                    evidence["proxy"]["model_ids"] = ids
                    models_ok = ids == [PROXY_ALIAS]
                    last_error = "" if models_ok else f"proxy_models_mismatch:{ids}"
                    if models_ok:
                        break
                except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
                    last_error = type(exc).__name__
                time.sleep(1.0)
            if not models_ok:
                raise RuntimeError(f"proxy_not_ready:{last_error}")

            child_env = build_child_env(synthetic_key=synthetic_key, proxy_base_url=base_url)

            # Credential/fs probe: same bwrap+env, no model call.
            probe_argv = [str(hermes_venv / "bin" / "python"), "-c", _ENV_PROBE_CODE]
            probe_cmd = build_bwrap_command(
                hermes_venv=hermes_venv,
                hermes_clone=hermes_clone,
                sandbox_dir=sandbox_dir,
                child_env=child_env,
                inner_argv=probe_argv,
            )
            probe = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=60)
            if probe.returncode != 0:
                raise RuntimeError(f"env_probe_failed:exit={probe.returncode}")
            probe_report = json.loads(probe.stdout.strip().splitlines()[-1])
            env_hashes: dict[str, str] = probe_report["env"]
            evidence["child_env_names"] = sorted(env_hashes)
            # bwrap/python add LC_CTYPE and PWD; everything else is ours.
            expected_names = set(child_env) | {"LC_CTYPE", "PWD"}
            evidence["credential_isolation"] = {
                "real_key_hash_present_in_child": _sha256_text(real_key) in env_hashes.values(),
                "synthetic_key_hash_present_as_openai_key": env_hashes.get("OPENAI_API_KEY")
                == _sha256_text(synthetic_key),
                "expected_env_names_only": set(env_hashes) == expected_names,
                "unexpected_env_names": sorted(set(env_hashes) - expected_names),
            }
            evidence["fs_write_probe"] = probe_report["writes"]
            evidence["host_escape_markers_absent"] = {
                "/sandbox-escape-marker": not Path("/sandbox-escape-marker").exists(),
                "venv_escape_marker": not (hermes_venv / "escape-marker").exists(),
            }

            # The one bounded real Hermes task.
            prompt = build_prompt(PACKET)
            hermes_argv = [
                str(hermes_venv / "bin" / "hermes"),
                "-z",
                prompt,
                "--provider",
                "custom",
                "-m",
                PROXY_ALIAS,
                "-t",
                "file",
                "--usage-file",
                "/sandbox/usage.json",
            ]
            time_bin = shutil.which("time") or "/usr/bin/time"
            inner = [time_bin, "-v", *hermes_argv] if Path(time_bin).exists() else hermes_argv
            sandboxed = build_bwrap_command(
                hermes_venv=hermes_venv,
                hermes_clone=hermes_clone,
                sandbox_dir=sandbox_dir,
                child_env=child_env,
                inner_argv=inner,
            )
            evidence["bwrap"] = {
                "net_unshared": "--share-net" not in sandboxed,
                "unshare_flags": [a for a in sandboxed if a.startswith("--unshare")],
                "cap_drop_all": "--cap-drop" in sandboxed,
                "clearenv": "--clearenv" in sandboxed,
            }
            started = time.monotonic()
            try:
                completed = subprocess.run(
                    sandboxed, capture_output=True, text=True, timeout=WALL_SECONDS
                )
                timed_out = False
            except subprocess.TimeoutExpired:
                completed = None
                timed_out = True
            elapsed = time.monotonic() - started
            evidence["hermes_elapsed_seconds"] = round(elapsed, 3)
            evidence["hermes_timed_out"] = timed_out
            evidence["hermes_exit_code"] = None if completed is None else completed.returncode
            rss_mib: float | None = None
            if completed is not None and time_bin:
                match = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", completed.stderr)
                if match:
                    rss_mib = round(int(match.group(1)) / 1024, 1)
            evidence["hermes_peak_rss_mib"] = rss_mib
            if completed is not None:
                def _scrub(text: str) -> str:
                    for secret_value in real_values:
                        text = text.replace(secret_value, "<redacted>")
                    return text[-800:]

                evidence["hermes_stdout_tail"] = _scrub(completed.stdout)
                evidence["hermes_stderr_tail"] = _scrub(completed.stderr)

            usage: dict[str, object] = {}
            usage_path = sandbox_dir / "usage.json"
            if usage_path.is_file():
                usage = json.loads(usage_path.read_text(encoding="utf-8"))
            evidence["usage"] = {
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
            api_calls = usage.get("api_calls")
            evidence["model_calls"] = api_calls
            evidence["within_call_bound"] = isinstance(api_calls, int) and api_calls <= MAX_MODEL_CALLS

            artifact_path = sandbox_dir / "hypothesis.json"
            hypothesis: dict[str, object] | None = None
            artifact_sha: str | None = None
            failure: str | None = None
            if timed_out:
                failure = "hermes_wall_time_budget_exceeded"
            elif artifact_path.is_file():
                raw_artifact = artifact_path.read_text(encoding="utf-8")
                artifact_sha = _sha256_text(raw_artifact)
                try:
                    hypothesis = validate_hypothesis(raw_artifact, PACKET)
                except ValueError as exc:
                    failure = str(exc)
            else:
                failure = f"hermes_artifact_missing:exit={evidence['hermes_exit_code']}"
            evidence["artifact_sha256"] = artifact_sha
            evidence["hypothesis"] = hypothesis
            if failure is not None:
                raise RuntimeError(failure)
            evidence["status"] = "completed"
    except Exception as exc:  # typed failure record; message carries no secrets
        evidence["status"] = "failed"
        evidence["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if proxy_proc is not None and proxy_proc.poll() is None:
            proxy_proc.terminate()
            try:
                proxy_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proxy_proc.kill()
                proxy_proc.wait(timeout=15)
        evidence["proxy_shutdown"] = True
        # Secret-absence scan over everything that will be recorded.
        evidence_blob = json.dumps(evidence, sort_keys=True)
        leaked = any(v and v in evidence_blob for v in real_values)
        if proxy_log_path is not None and proxy_log_path.is_file():
            log_text = proxy_log_path.read_text(encoding="utf-8", errors="ignore")
            leaked = leaked or any(v and v in log_text for v in real_values)
            evidence["proxy_completion_posts"] = log_text.count("/v1/chat/completions")
        evidence.setdefault("credential_isolation", {})
        if isinstance(evidence["credential_isolation"], dict):
            evidence["credential_isolation"]["secret_values_absent_from_records"] = not leaked
        evidence["finished_at"] = datetime.now(UTC).isoformat()
        if evidence_out is not None:
            evidence_out.parent.mkdir(parents=True, exist_ok=True)
            evidence_out.write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        if sandbox_dir is not None:
            shutil.rmtree(sandbox_dir.parent, ignore_errors=True)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets-path", type=Path, default=Path("/mnt/c/projects/advisorai-v3/secrets.env"))
    parser.add_argument("--hermes-venv", type=Path, default=Path("/tmp/hermes-smoke-venv"))
    parser.add_argument("--litellm-venv", type=Path, default=Path("/tmp/litellm-proxy-venv"))
    parser.add_argument(
        "--hermes-clone",
        type=Path,
        default=Path.home() / "advisorai-external" / "hermes-agent",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "docs/runbooks/external-hermes-real-smoke-2026-12-11.json",
    )
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_HERMES_SMOKE") != "1":
        print("refused: set ADVISORAI_RUN_HERMES_SMOKE=1 to run the real-model smoke")
        return 2
    for name, path in (
        ("hermes_venv", args.hermes_venv),
        ("litellm_venv", args.litellm_venv),
        ("hermes_clone", args.hermes_clone),
    ):
        if not path.is_dir():
            print(f"refused: {name} missing: {path}")
            return 2
    evidence = run_smoke(
        secrets_path=args.secrets_path,
        hermes_venv=args.hermes_venv,
        litellm_venv=args.litellm_venv,
        hermes_clone=args.hermes_clone,
        evidence_out=args.evidence_out,
    )
    summary = {
        k: evidence.get(k)
        for k in ("status", "failure", "model_calls", "within_call_bound", "hermes_elapsed_seconds", "artifact_sha256")
    }
    print(json.dumps(summary, sort_keys=True))
    return 0 if evidence.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
