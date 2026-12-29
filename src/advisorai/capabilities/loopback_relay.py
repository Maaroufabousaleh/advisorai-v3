"""Stdlib-only loopback relay between a TCP loopback port and a unix socket.

Two directions, deliberately asymmetric in trust:

* Host side (``--uds PATH --tcp-host 127.0.0.1 --tcp-port N``): listens on a
  unix socket and forwards every connection to the one loopback TCP proxy.
  Used because LiteLLM 1.113's CLI exposes no ``--uds`` option (uvicorn does,
  litellm does not thread it through), so the proxy itself stays on TCP
  loopback and this relay is the only thing that publishes it as a socket.
* Sandbox side (``--tcp-listen-port N --uds PATH``): listens on
  ``127.0.0.1:N`` INSIDE the bubblewrap network namespace and forwards to
  the single bound unix socket. The sandbox still has no route out: its
  netns contains only loopback, so the relay port is the sole reachable
  endpoint and external egress/DNS is denied by construction, not policy.

``--exec CMD...`` (sandbox side only): start the relay, then run CMD as a
child with inherited stdio and propagate its exit code. The relay dies with
this process; there is no long-lived daemon to leak past the sandbox.

Security invariants, all fail-closed:
- TCP listen is loopback-only (127.0.0.1), enforced in code.
- TCP target is loopback-only (127.0.0.1/localhost), enforced in code.
- The unix-socket path must not already exist (no hijack of a foreign
  socket); the created socket is chmod 0600.
- Exactly one unix socket is ever contacted; there is no config surface
  by which a sandbox child can widen the destination.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_CHUNK = 64 * 1024
_MAX_CONNECTIONS = 64
# AF_UNIX sun_path holds 108 bytes incl. NUL on Linux (107 usable). Keep a
# margin so the relay fails fast with a typed error instead of an opaque
# OSError from bind(), and so callers can preflight the length.
MAX_UDS_PATH_BYTES = 100


def check_uds_path_length(uds_path: str) -> None:
    """Typed fail-fast if ``uds_path`` cannot fit in sun_path."""
    size = len(os.fsencode(uds_path))
    if size > MAX_UDS_PATH_BYTES:
        raise ValueError(
            f"loopback_relay_uds_path_too_long:{size}>{MAX_UDS_PATH_BYTES}:{uds_path}"
        )


def make_short_uds_path() -> Path:
    """Fresh short socket path under /tmp (never under a long work tree)."""
    directory = Path(tempfile.mkdtemp(prefix="rly-", dir="/tmp"))
    uds_path = directory / "p.sock"
    check_uds_path_length(str(uds_path))
    return uds_path


def probe_uds_connectable(uds_path: str, *, timeout_seconds: float = 0.5) -> bool:
    """True iff a client can actually connect (listening), not merely exist.

    A stale socket file left by a dead relay exists but refuses connects;
    file existence alone is a false-ready. One probe connection is
    accepted-and-closed by the relay accept loop (EOF pump, harmless).
    """
    if not Path(uds_path).is_socket():
        return False
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(timeout_seconds)
    try:
        probe.connect(uds_path)
    except OSError:
        return False
    finally:
        probe.close()
    return True


def build_relay_child_env() -> dict[str, str]:
    """Sanitized env for the host relay child: no inherited secrets/paths.

    The relay is stdlib-only; it needs a PATH and unbuffered stdio so its
    startup diagnostics reach the log file even if it is SIGTERM'd.
    """
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _log(message: str) -> None:
    """Structured startup log line, flushed (survives SIGTERM reap)."""
    print(message, flush=True)


def bring_loopback_up() -> None:
    """Best-effort ``lo`` up via SIOCSIFFLAGS.

    bubblewrap 0.9 already brings loopback up in the fresh netns, and with
    ``--cap-drop ALL`` the ioctl is typically EPERM, so failure here is not
    fatal by itself: the subsequent bind/connect is the real proof. If lo
    were down and could not be raised, listening on 127.0.0.1 fails and the
    shim exits non-zero before exec'ing anything (fail closed).
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        flags = struct.unpack(
            "16sh", fcntl.ioctl(sock.fileno(), 0x8913, struct.pack("16sh", b"lo", 0))
        )[1]
        fcntl.ioctl(sock.fileno(), 0x8914, struct.pack("16sh", b"lo", flags | 0x1 | 0x40))
    except OSError:
        pass
    finally:
        sock.close()


def _connect_tcp_blocking(tcp_host: str, tcp_port: int) -> socket.socket:
    sock = socket.create_connection((tcp_host, tcp_port), timeout=30)
    # The 30s deadline bounds connect only; create_connection leaves it on
    # the socket, which would sever any response idle >30s mid-pump.
    sock.settimeout(None)
    return sock


def _connect_uds_blocking(uds_path: str) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(30)
    try:
        sock.connect(uds_path)
    except BaseException:
        sock.close()
        raise
    sock.settimeout(None)  # connect deadline only; pumps block indefinitely
    return sock


def _pump(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(_CHUNK)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _forward_pair(client: socket.socket, upstream: socket.socket) -> None:
    thread = threading.Thread(target=_pump, args=(upstream, client), daemon=True)
    thread.start()
    _pump(client, upstream)
    thread.join(timeout=10)
    for sock in (client, upstream):
        try:
            sock.close()
        except OSError:
            pass


def _serve_accept_loop(
    listener: socket.socket,
    connect_upstream: object,
    slots: threading.BoundedSemaphore,
) -> None:
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        if not slots.acquire(blocking=False):
            client.close()
            continue
        try:
            upstream = connect_upstream()  # type: ignore[operator]
        except OSError:
            slots.release()
            client.close()
            continue

        def run(client=client, upstream=upstream) -> None:  # noqa: B023 - bound at def time
            try:
                _forward_pair(client, upstream)
            finally:
                slots.release()

        threading.Thread(target=run, daemon=True).start()


def serve_uds_to_tcp(uds_path: str, tcp_host: str, tcp_port: int) -> socket.socket:
    """Host side: bind UDS (refusing pre-existing paths), forward to TCP."""
    if tcp_host not in _LOOPBACK_HOSTS:
        raise ValueError(f"loopback_relay_tcp_target_not_loopback:{tcp_host}")
    check_uds_path_length(uds_path)
    if os.path.lexists(uds_path):
        raise FileExistsError(f"loopback_relay_uds_path_exists_refusing:{uds_path}")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(uds_path)
        os.chmod(uds_path, 0o600)
        listener.listen(16)
    except BaseException:
        listener.close()
        raise

    def connect() -> socket.socket:
        return _connect_tcp_blocking(tcp_host, tcp_port)

    slots = threading.BoundedSemaphore(_MAX_CONNECTIONS)
    threading.Thread(
        target=_serve_accept_loop, args=(listener, connect, slots), daemon=True
    ).start()
    return listener


def serve_tcp_to_uds(tcp_port: int, uds_path: str) -> socket.socket:
    """Sandbox side: listen on 127.0.0.1 only, forward to the one UDS."""
    check_uds_path_length(uds_path)
    bring_loopback_up()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", tcp_port))
        listener.listen(16)
    except BaseException:
        listener.close()
        raise

    def connect() -> socket.socket:
        return _connect_uds_blocking(uds_path)

    slots = threading.BoundedSemaphore(_MAX_CONNECTIONS)
    threading.Thread(
        target=_serve_accept_loop, args=(listener, connect, slots), daemon=True
    ).start()
    return listener


def _run_exec(listener: socket.socket, child_argv: list[str]) -> int:
    child = subprocess.Popen(child_argv)

    def forward(signum: int, _frame: object) -> None:
        if child.poll() is None:
            child.send_signal(signum)

    previous_term = signal.signal(signal.SIGTERM, forward)
    previous_int = signal.signal(signal.SIGINT, forward)
    try:
        returncode = child.wait()
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        signal.signal(signal.SIGINT, previous_int)
        listener.close()
    return 128 + (-returncode) if returncode < 0 else returncode


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    child_argv: list[str] = []
    if "--exec" in raw:
        split = raw.index("--exec")
        child_argv = raw[split + 1 :]
        raw = raw[:split]
        if not child_argv:
            print("loopback_relay_failed:exec_without_command", file=sys.stderr, flush=True)
            return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uds", required=True, help="unix socket path (the one relay endpoint)")
    parser.add_argument(
        "--tcp-host", default="127.0.0.1", help="host mode: TCP target host (loopback only)"
    )
    parser.add_argument("--tcp-port", type=int, help="host mode: TCP target port")
    parser.add_argument(
        "--tcp-listen-host", default="127.0.0.1", help="sandbox mode: listen host (loopback only)"
    )
    parser.add_argument("--tcp-listen-port", type=int, help="sandbox mode: TCP listen port")
    args = parser.parse_args(raw)

    host_mode = args.tcp_port is not None
    sandbox_mode = args.tcp_listen_port is not None
    mode = "sandbox" if sandbox_mode else "host"
    _log(
        f"loopback_relay_starting:mode={mode} uds={args.uds} "
        f"tcp_host={args.tcp_host} tcp_port={args.tcp_port} "
        f"tcp_listen={args.tcp_listen_host}:{args.tcp_listen_port}"
    )
    if host_mode == sandbox_mode:
        print(
            "loopback_relay_failed:exactly_one_mode_required", file=sys.stderr, flush=True
        )
        return 2
    if child_argv and not sandbox_mode:
        print(
            "loopback_relay_failed:exec_requires_sandbox_mode", file=sys.stderr, flush=True
        )
        return 2
    try:
        if sandbox_mode:
            if args.tcp_listen_host not in _LOOPBACK_HOSTS:
                raise ValueError(f"loopback_relay_listen_not_loopback:{args.tcp_listen_host}")
            listener = serve_tcp_to_uds(args.tcp_listen_port, args.uds)
        else:
            listener = serve_uds_to_tcp(args.uds, args.tcp_host, args.tcp_port)
    except (OSError, ValueError) as exc:
        print(f"loopback_relay_failed:{exc}", file=sys.stderr, flush=True)
        return 1
    _log(f"loopback_relay_listening:mode={mode} uds={args.uds}")
    if child_argv:
        return _run_exec(listener, child_argv)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        listener.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
