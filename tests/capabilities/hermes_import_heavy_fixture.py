"""Import-heavy Hermes task fixture.

Allocating at import time (and retaining the blob) is the point: on the
host-sandbox path the child baseline is captured before this module is
imported, so this allocation must count against the memory budget rather
than being absorbed into the baseline.
"""

_BLOB = bytearray(192 * 1024 * 1024)
for _index in range(0, len(_BLOB), 4096):
    _BLOB[_index] = 1


def task():
    return {"imported_bytes": len(_BLOB)}
