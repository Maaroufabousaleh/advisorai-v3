"""CLI wrapper for advisorai.capabilities.loopback_relay (stdlib relay core).

Host side publishes the loopback TCP proxy on a unix socket; the sandbox
shim (same file, copied or bound in) republishes it on TCP loopback inside
the unshared network namespace. See the package module for the invariants.

The core module is loaded DIRECTLY from its file, never via the
``advisorai.capabilities`` package: that package's ``__init__`` pulls in
broker/foundry/contracts (pydantic, logfire; ~8-11 s cold import measured
2026-12-11), which under load blew the 15 s per-attempt relay startup
budget and got the relay SIGTERM'd mid-import with an empty log
(campaign2 trial-4, campaign1 T8). The core is stdlib-only, so direct
load starts in ~0.15 s and needs no project dependencies at all.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_CORE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "advisorai"
    / "capabilities"
    / "loopback_relay.py"
)
_SPEC = importlib.util.spec_from_file_location("advisorai_loopback_relay_core", _CORE)
if _SPEC is None or _SPEC.loader is None:  # pragma: no cover - missing repo file
    print(f"loopback_relay_failed:core_missing:{_CORE}", file=sys.stderr, flush=True)
    raise SystemExit(1)
_core = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_core)
main = _core.main

if __name__ == "__main__":
    raise SystemExit(main())
