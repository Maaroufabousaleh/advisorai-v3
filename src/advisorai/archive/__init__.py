"""Archive backend adapters: rclone-crypt (remote) and local filesystem."""

from .local import LocalFilesystemBackend
from .rclone import (
    RcloneArchiveConfig,
    RcloneCommandError,
    RcloneCryptBackend,
    RcloneProviderConfig,
)

__all__ = [
    "LocalFilesystemBackend",
    "RcloneArchiveConfig",
    "RcloneCommandError",
    "RcloneCryptBackend",
    "RcloneProviderConfig",
]
