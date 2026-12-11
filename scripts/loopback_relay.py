"""CLI wrapper for advisorai.capabilities.loopback_relay (stdlib relay core).

Host side publishes the loopback TCP proxy on a unix socket; the sandbox
shim (same file, copied or bound in) republishes it on TCP loopback inside
the unshared network namespace. See the package module for the invariants.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from advisorai.capabilities.loopback_relay import main

if __name__ == "__main__":
    raise SystemExit(main())
