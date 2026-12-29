"""Loopback-UDS relay: sandbox reaches the proxy, nothing else reaches out.

Adversarial shape: a fake upstream HTTP server stands in for the LiteLLM
proxy on the host. The host relay exposes it on a unix socket; the sandbox
(netns unshared, no --share-net) gets only that one socket file bound in,
plus an in-sandbox TCP->UDS shim. Tests prove through REAL bubblewrap that
the relay path works while egress, DNS, the host port directly, and other
loopback ports are all denied, and that credentials do not cross.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from advisorai.capabilities.foundry import HermesIsolationRunner, HermesSandboxPolicy

_REPO = Path(__file__).resolve().parents[2]
_RELAY_SCRIPT = _REPO / "scripts" / "loopback_relay.py"
_SPEC = importlib.util.spec_from_file_location(
    "hermes_smoke_for_relay", _REPO / "scripts" / "run_hermes_real_model_smoke.py"
)
assert _SPEC is not None and _SPEC.loader is not None
smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(smoke)


class _FakeProxyHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API name
        body = json.dumps({"data": [{"id": "fake-proxy"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class _FakeProxy:
    def __enter__(self) -> ThreadingHTTPServer:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeProxyHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self.server

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_host_relay(uds_path: Path, tcp_port: int) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        [
            sys.executable,
            str(_RELAY_SCRIPT),
            "--uds",
            str(uds_path),
            "--tcp-host",
            "127.0.0.1",
            "--tcp-port",
            str(tcp_port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"host relay exited early rc={proc.returncode}")
        if uds_path.exists():
            try:
                with socket.socket(socket.AF_UNIX) as probe:
                    probe.settimeout(2)
                    probe.connect(str(uds_path))
                return proc
            except OSError:
                pass
        time.sleep(0.1)
    proc.kill()
    raise AssertionError("host relay did not create its unix socket in time")


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def _bwrap_usable() -> bool:
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False
    try:
        completed = subprocess.run(
            [
                bwrap,
                "--unshare-all",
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


_PROXY_PORT = 0


def _loopback_proxy_task():
    import http.client as _http

    conn = _http.HTTPConnection("127.0.0.1", _PROXY_PORT, timeout=5)
    conn.request("GET", "/v1/models", headers={"Authorization": "Bearer synthetic"})
    resp = conn.getresponse()
    return {
        "status": resp.status,
        "body": resp.read().decode("utf-8", "replace"),
        "broker_env_present": "BROKER_API_KEY" in os.environ,
    }


# ---------------------------------------------------------------- unit guards


def test_relay_option_requires_host_sandbox_and_both_halves(tmp_path):
    policy = HermesSandboxPolicy(
        mode="builder",
        cpu_seconds=2,
        memory_mib=512,
        wall_time_seconds=5,
        loopback_proxy_port=12345,
    )
    with pytest.raises(ValueError, match="loopback_proxy_socket"):
        HermesIsolationRunner(policy, loopback_proxy_socket=tmp_path / "proxy.sock")
    host_policy = HermesSandboxPolicy(
        mode="builder",
        cpu_seconds=2,
        memory_mib=512,
        wall_time_seconds=5,
        require_host_sandbox=True,
        loopback_proxy_port=12345,
    )
    with pytest.raises(ValueError, match="loopback_proxy_socket"):
        HermesIsolationRunner(host_policy)  # port without socket: fail closed
    with pytest.raises(ValueError):
        HermesSandboxPolicy(
            mode="builder",
            cpu_seconds=2,
            memory_mib=512,
            wall_time_seconds=5,
            loopback_proxy_port=70000,
        )


def test_host_sandbox_missing_uds_socket_fails_closed(tmp_path):
    policy = HermesSandboxPolicy(
        mode="builder",
        cpu_seconds=2,
        memory_mib=512,
        wall_time_seconds=5,
        require_host_sandbox=True,
        loopback_proxy_port=12345,
    )
    runner = HermesIsolationRunner(policy, loopback_proxy_socket=tmp_path / "absent.sock")
    result = runner.run(task_name="relay-missing-socket", task=_loopback_proxy_task)
    assert not result.passed
    assert result.error == "host_sandbox_loopback_proxy_socket_unavailable"


def test_relay_cli_rejects_non_loopback_listen_and_target(tmp_path):
    uds = tmp_path / "p.sock"
    bad_listen = subprocess.run(
        [
            sys.executable,
            str(_RELAY_SCRIPT),
            "--uds",
            str(uds),
            "--tcp-listen-host",
            "0.0.0.0",
            "--tcp-listen-port",
            "9",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert bad_listen.returncode != 0
    assert not uds.exists()
    bad_target = subprocess.run(
        [
            sys.executable,
            str(_RELAY_SCRIPT),
            "--uds",
            str(uds),
            "--tcp-host",
            "8.8.8.8",
            "--tcp-port",
            "53",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert bad_target.returncode != 0


def test_short_uds_path_guard_and_connect_probe(tmp_path):
    from advisorai.capabilities.loopback_relay import (
        make_short_uds_path,
        probe_uds_connectable,
        serve_uds_to_tcp,
    )

    short = make_short_uds_path()
    try:
        assert len(str(short).encode()) <= 100
        assert str(short).startswith("/tmp/")
        assert probe_uds_connectable(str(short)) is False  # does not exist yet
        with pytest.raises(ValueError, match="loopback_relay_uds_path_too_long"):
            serve_uds_to_tcp("/tmp/" + "x" * 120 + "/p.sock", "127.0.0.1", 9)
        # Stale bound-but-not-listening socket file: exists, NOT ready.
        stale = tmp_path / "stale.sock"
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(str(stale))
        try:
            assert stale.is_socket()
            assert probe_uds_connectable(str(stale)) is False
        finally:
            srv.close()
        live = socket.socket(socket.AF_UNIX)
        live.bind(str(short))
        live.listen(4)
        try:
            assert probe_uds_connectable(str(short)) is True
        finally:
            live.close()
    finally:
        shutil.rmtree(short.parent, ignore_errors=True)


def test_wrapper_relay_roundtrip_fast_with_flushed_startup_log(tmp_path):
    from advisorai.capabilities.loopback_relay import (
        build_relay_child_env,
        make_short_uds_path,
        probe_uds_connectable,
    )

    # Sanitized child env: exactly the stdlib-relay needs, nothing inherited.
    assert set(build_relay_child_env()) == {
        "PATH",
        "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE",
    }
    with _FakeProxy() as fake:
        fake_port = int(fake.server_address[1])
        uds = make_short_uds_path()
        log_path = tmp_path / "relay.log"
        proc: subprocess.Popen[str] | None = None
        try:
            started = time.monotonic()
            with log_path.open("w", encoding="utf-8") as log_fh:
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-u",
                        str(_RELAY_SCRIPT),
                        "--uds",
                        str(uds),
                        "--tcp-host",
                        "127.0.0.1",
                        "--tcp-port",
                        str(fake_port),
                    ],
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=build_relay_child_env(),
                )
            deadline = started + 5
            while time.monotonic() < deadline and proc.poll() is None:
                if probe_uds_connectable(str(uds)):
                    break
                time.sleep(0.05)
            # Direct-load wrapper starts in ~0.15 s; the old package-import
            # path took ~11 s and blew the 15 s campaign attempt budget.
            assert proc.poll() is None
            assert probe_uds_connectable(str(uds))
            assert time.monotonic() - started < 5
            # Flushed while still alive (empty-log failure mode stays dead).
            assert "loopback_relay_listening" in log_path.read_text(encoding="utf-8")
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(5)
                client.connect(str(uds))
                client.sendall(
                    b"GET /v1/models HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
                )
                payload = b""
                while chunk := client.recv(4096):
                    payload += chunk
            assert b"fake-proxy" in payload
        finally:
            if proc is not None:
                _stop(proc)
            shutil.rmtree(uds.parent, ignore_errors=True)


def test_wrapper_relay_stale_and_long_paths_fail_fast_typed(tmp_path):
    from advisorai.capabilities.loopback_relay import build_relay_child_env

    stale = tmp_path / "p.sock"
    stale.write_text("stale", encoding="utf-8")
    log_path = tmp_path / "relay.log"
    with log_path.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-u",
                str(_RELAY_SCRIPT),
                "--uds",
                str(stale),
                "--tcp-host",
                "127.0.0.1",
                "--tcp-port",
                "9",
            ],
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            text=True,
            env=build_relay_child_env(),
        )
    assert proc.wait(timeout=10) == 1
    assert "loopback_relay_uds_path_exists_refusing" in log_path.read_text(encoding="utf-8")

    long_uds = "/tmp/" + "x" * 120 + "/p.sock"
    completed = subprocess.run(
        [
            sys.executable,
            "-u",
            str(_RELAY_SCRIPT),
            "--uds",
            long_uds,
            "--tcp-host",
            "127.0.0.1",
            "--tcp-port",
            "9",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=build_relay_child_env(),
    )
    assert completed.returncode == 1
    assert "loopback_relay_uds_path_too_long" in completed.stderr


def test_relay_connect_helpers_clear_connect_timeout(tmp_path):
    # Regression: create_connection(timeout=30) leaves the deadline on the
    # socket; uncleared, it severed buffered-SSE responses idle >30s
    # mid-pump (the super-vl ~70s hermes aborts). Connect helpers must
    # return blocking sockets.
    from advisorai.capabilities.loopback_relay import (
        _connect_tcp_blocking,
        _connect_uds_blocking,
    )

    tcp_listener = socket.socket()
    tcp_listener.bind(("127.0.0.1", 0))
    tcp_listener.listen(1)
    tcp_port = int(tcp_listener.getsockname()[1])
    uds_path = str(tmp_path / "p.sock")
    uds_listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    uds_listener.bind(uds_path)
    uds_listener.listen(1)
    try:
        tcp_sock = _connect_tcp_blocking("127.0.0.1", tcp_port)
        try:
            assert tcp_sock.gettimeout() is None
        finally:
            tcp_sock.close()
        uds_sock = _connect_uds_blocking(uds_path)
        try:
            assert uds_sock.gettimeout() is None
        finally:
            uds_sock.close()
    finally:
        tcp_listener.close()
        uds_listener.close()


def test_smoke_isolated_bwrap_wraps_inner_in_shim_and_binds_only_socket(tmp_path):
    env = smoke.build_child_env(synthetic_key="sk-fake", proxy_base_url="http://127.0.0.1:9/v1")
    uds = tmp_path / "proxy.sock"
    cmd = smoke.build_bwrap_command(
        hermes_venv=Path("/tmp/hermes-smoke-venv"),
        hermes_clone=Path("/tmp/hermes-agent"),
        sandbox_dir=tmp_path,
        child_env=env,
        inner_argv=["hermes", "-z", "hi"],
        network_mode="isolated",
        proxy_uds_path=uds,
        proxy_tcp_port=9,
    )
    assert "--share-net" not in cmd
    assert "--unshare-all" in cmd
    bind_at = cmd.index("--ro-bind", cmd.index(str(uds)) - 1) if str(uds) in cmd else -1
    assert bind_at >= 0
    assert cmd[bind_at + 2] == str(uds)  # destination is the same single socket file
    inner = cmd[cmd.index("--") + 1 :]
    assert "loopback_relay.py" in inner[1]
    assert "--exec" in inner
    assert inner[inner.index("--exec") + 1 :] == ["hermes", "-z", "hi"]


def test_smoke_isolated_mode_requires_uds_port_and_relay(tmp_path):
    env = smoke.build_child_env(synthetic_key="sk-fake", proxy_base_url="http://127.0.0.1:9/v1")
    with pytest.raises(RuntimeError, match="loopback"):
        smoke.build_bwrap_command(
            hermes_venv=Path("/tmp/hermes-smoke-venv"),
            hermes_clone=Path("/tmp/hermes-agent"),
            sandbox_dir=tmp_path,
            child_env=env,
            inner_argv=["hermes"],
            network_mode="isolated",
        )


# ------------------------------------------------------------ foundry end-to-end


@pytest.mark.skipif(not _bwrap_usable(), reason="bubblewrap unavailable or user namespaces denied")
def test_foundry_host_sandbox_reaches_proxy_via_loopback_relay(tmp_path, monkeypatch):
    monkeypatch.setenv("BROKER_API_KEY", "must-not-cross-boundary")
    global _PROXY_PORT
    _PROXY_PORT = _free_port()
    with _FakeProxy() as fake:
        fake_port = int(fake.server_address[1])
        uds = tmp_path / "proxy.sock"
        relay = _start_host_relay(uds, fake_port)
        try:
            policy = HermesSandboxPolicy(
                mode="builder",
                cpu_seconds=30,
                memory_mib=512,
                wall_time_seconds=60,
                require_host_sandbox=True,
                loopback_proxy_port=_PROXY_PORT,
            )
            runner = HermesIsolationRunner(policy, loopback_proxy_socket=uds)
            result = runner.run(task_name="loopback-relay-task", task=_loopback_proxy_task)
        finally:
            _stop(relay)
    assert result.host_sandbox
    assert result.passed, result.error
    assert result.output["status"] == 200
    assert "fake-proxy" in result.output["body"]
    assert result.output["broker_env_present"] is False  # credential scrub unchanged
    assert not result.network_access_attempted


# ------------------------------------------- direct bwrap adversarial egress probe


_PROBE_CODE = """
import http.client, json, os, socket, sys
port = int(sys.argv[1]); fake_port = int(sys.argv[2])
out = {}
try:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/v1/models")
    resp = conn.getresponse()
    out["relay"] = {"status": resp.status, "body": resp.read().decode("utf-8", "replace")[:200]}
except Exception as exc:
    out["relay"] = {"error": type(exc).__name__}
def attempt(label, fn):
    try:
        fn(); out[label] = "OPEN"
    except Exception as exc:
        out[label] = type(exc).__name__ + ":" + str(exc)[:80]
attempt("egress_ip", lambda: socket.create_connection(("8.8.8.8", 53), timeout=3).close())
attempt("egress_name", lambda: socket.create_connection(("example.com", 80), timeout=3).close())
attempt("dns", lambda: socket.gethostbyname("example.com"))
attempt("direct_host_port", lambda: socket.create_connection(("127.0.0.1", fake_port), timeout=3).close())
attempt("other_loopback_port", lambda: socket.create_connection(("127.0.0.1", 9), timeout=3).close())
def udp():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
        u.settimeout(3); u.connect(("8.8.8.8", 53)); u.send(b"x")
attempt("udp_egress", udp)
def other_uds():
    with socket.socket(socket.AF_UNIX) as u:
        u.settimeout(3); u.connect("/tmp/not-the-proxy.sock")
attempt("other_uds", other_uds)
out["env_names"] = sorted(os.environ)
print(json.dumps(out, sort_keys=True))
"""


@pytest.mark.skipif(not _bwrap_usable(), reason="bubblewrap unavailable or user namespaces denied")
def test_bwrap_netns_relay_works_but_egress_dns_and_other_ports_denied(tmp_path):
    with _FakeProxy() as fake:
        fake_port = int(fake.server_address[1])
        uds = tmp_path / "proxy.sock"
        relay = _start_host_relay(uds, fake_port)
        try:
            sandbox = tmp_path / "sandbox"
            sandbox.mkdir()
            relay_copy = (
                Path(__file__).resolve().parents[2]
                / "src"
                / "advisorai"
                / "capabilities"
                / "loopback_relay.py"
            )
            (sandbox / "loopback_relay.py").write_text(
                relay_copy.read_text(encoding="utf-8"), encoding="utf-8"
            )
            in_port = _free_port()
            python = "/usr/bin/python3"
            cmd = [
                shutil.which("bwrap"),
                "--unshare-all",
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
            for root in ("/usr", "/lib", "/lib64", "/etc"):
                cmd.extend(["--ro-bind", root, root])
            cmd.extend(
                [
                    "--ro-bind",
                    str(uds),
                    str(uds),
                    "--bind",
                    str(sandbox),
                    "/sandbox",
                    "--chdir",
                    "/sandbox",
                    "--clearenv",
                    "--setenv",
                    "PATH",
                    "/usr/bin:/bin",
                    "--setenv",
                    "OPENAI_API_KEY",
                    "sk-synthetic-only",
                    "--",
                    python,
                    "/sandbox/loopback_relay.py",
                    "--tcp-listen-port",
                    str(in_port),
                    "--uds",
                    str(uds),
                    "--exec",
                    python,
                    "-c",
                    _PROBE_CODE,
                    str(in_port),
                    str(fake_port),
                ]
            )
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=90,
                env={
                    **os.environ,
                    "BROKER_API_KEY": "must-not-cross-boundary",
                },
            )
        finally:
            _stop(relay)
    assert completed.returncode == 0, completed.stderr[-2000:]
    report = json.loads(completed.stdout.strip().splitlines()[-1])
    assert report["relay"]["status"] == 200
    assert "fake-proxy" in report["relay"]["body"]
    for label in (
        "egress_ip",
        "egress_name",
        "dns",
        "direct_host_port",
        "other_loopback_port",
        "udp_egress",
        "other_uds",
    ):
        assert report[label] != "OPEN", label
        assert (
            "Errno" in report[label]
            or "gaierror" in report[label]
            or "refused" in report[label].lower()
        ), (label, report[label])
    assert "BROKER_API_KEY" not in report["env_names"]
    assert "OPENROUTER_API_KEY" not in report["env_names"]
    assert report["env_names"] == ["LC_CTYPE", "OPENAI_API_KEY", "PATH", "PWD"] or set(
        report["env_names"]
    ) <= {
        "LC_CTYPE",
        "OPENAI_API_KEY",
        "PATH",
        "PWD",
    }
