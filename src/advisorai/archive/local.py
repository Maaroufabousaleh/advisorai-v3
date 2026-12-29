"""Controlled local-filesystem ``ArchiveBackend`` (slice S9, test/drill use).

Objects live under a caller-chosen root at the exact content-addressed
keys the S8 planner emits (``entries/<2-hex>/<sha256>``), so a local drill
exercises the same key layout, put/verify/resume semantics, and catalogue
event recording as a remote provider — without any network or credential
surface. This backend is *not* a COLD qualification: it is a controlled
local mirror for tests and drills. The transfer queue still requires the
provider to be explicitly qualified (or explicitly overridden) before it
will run against it; see ``advisorai.lake.transfer_queue``.

Writes are atomic per object (temp file in the destination directory,
fsync, ``os.replace``, directory fsync) and idempotent: re-putting the
same key with the same payload — the S9 resume path — simply rewrites
identical bytes.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path, PurePosixPath

from advisorai.ports import ArchiveObject


def _safe_key(key: str) -> str:
    path = PurePosixPath(key)
    if (
        not key.strip()
        or "\\" in key
        or path.is_absolute()
        or ".." in path.parts
        or any(not part or part == "." for part in path.parts)
    ):
        raise ValueError("archive key must be a safe relative POSIX path without traversal")
    return key.strip()


class LocalFilesystemBackend:
    """Filesystem ``ArchiveBackend`` rooted at one controlled directory."""

    def __init__(self, root: Path, *, name: str = "local") -> None:
        normalized = name.strip().lower() if isinstance(name, str) else ""
        if not normalized:
            raise ValueError("local archive provider name cannot be blank")
        self.name = normalized
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, key: str) -> Path:
        """Filesystem path of one object (drill/inspection helper)."""
        return self.root.joinpath(*PurePosixPath(_safe_key(key)).parts)

    def put(self, key: str, payload: bytes) -> ArchiveObject:
        key = _safe_key(key)
        destination = self.path_for(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".advisorai-put-", dir=destination.parent)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, destination)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        _fsync_dir(destination.parent)
        return ArchiveObject(
            key=key,
            content_hash=hashlib.sha256(payload).hexdigest(),
            size_bytes=len(payload),
            encrypted=False,
        )

    def get(self, key: str) -> bytes:
        return self.path_for(key).read_bytes()

    def verify(self, obj: ArchiveObject) -> bool:
        try:
            payload = self.get(obj.key)
        except OSError:
            return False
        return (
            len(payload) == obj.size_bytes
            and hashlib.sha256(payload).hexdigest() == obj.content_hash
        )


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


__all__ = ["LocalFilesystemBackend"]
