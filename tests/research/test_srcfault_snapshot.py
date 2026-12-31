"""I5-SRCFAULT: fault injection over the pinned BTCUSDT/ETHUSDT snapshot loader.

Covers the qualification gate (``qualify_snapshot``, manifest ``bars_sha256``
pinned) and the replay loader (``load_snapshot_bars``) used by the I1/I5
paths, plus the acquisition fetch path (``fetch_month``). Faults are injected
into synthetic snapshots only: no network, no credentials, no real snapshot
bytes. Assertions record the CURRENT contract; where a fault is not handled
(e.g. no revision metadata, no bounded retry/backoff) the test pins the
observed fail-closed behaviour and the gap is recorded in the evidence note.
"""

from __future__ import annotations

import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError

import pytest

from advisorai.research import btc_spot
from advisorai.research.btc_spot import (
    INTERVAL_MS,
    SYMBOL,
    build_snapshot,
    fetch_month,
    qualify_snapshot,
)
from advisorai.research.replay import load_snapshot_bars

CUTOFF = "2024-01-06"


def _ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def _row(day: str, close: str = "101.0") -> list[str]:
    open_ms = _ms(day)
    return [
        str(open_ms),
        "100.0",
        "102.0",
        "99.0",
        close,
        "123.456",
        str(open_ms + INTERVAL_MS - 1),
        "1000.0",
        "10",
        "50.0",
        "500.0",
        "0",
    ]


def _klines(start: str = "2024-01-01", count: int = 5) -> list[list[str]]:
    base = datetime.fromisoformat(start).date()
    return [_row((base + timedelta(days=i)).isoformat()) for i in range(count)]


def _snapshot(tmp_path: Path, name: str = "snap") -> Path:
    root = tmp_path / name
    build_snapshot(_klines(), root, fetched_at="2024-01-06T00:00:00Z")
    return root


def _bars(root: Path) -> dict:
    return json.loads((root / "bars.json").read_text())


def _write_bars(root: Path, payload: dict) -> None:
    (root / "bars.json").write_text(json.dumps(payload, indent=1) + "\n")


def _repin(root: Path) -> str:
    """Recompute the manifest pin to match injected bars bytes.

    This isolates structural faults (gap/duplicate) from the hash-mismatch
    check, exercising the validator's own invariants.
    """
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    payload = (root / "bars.json").read_bytes()
    manifest["bars_sha256"] = hashlib.sha256(payload).hexdigest()
    manifest["rows"] = len(_bars(root)[SYMBOL])
    manifest_path.write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest["bars_sha256"]


def test_dropped_bar_gap_fails_closed_and_loader_does_not_fill(tmp_path):
    root = _snapshot(tmp_path)
    payload = _bars(root)
    del payload[SYMBOL][2]  # drop 2024-01-03 from the middle
    _write_bars(root, payload)
    _repin(root)
    before = (
        (root / "bars.json").read_bytes(),
        (root / "manifest.json").read_bytes(),
    )
    with pytest.raises(ValueError, match=r"date gap 2024-01-02\.\.2024-01-04"):
        qualify_snapshot(root, as_of_ms=_ms(CUTOFF))
    # Fail closed: no report is returned and the snapshot is not repaired.
    assert (
        (root / "bars.json").read_bytes(),
        (root / "manifest.json").read_bytes(),
    ) == before
    # The raw loader serves the rows it has; it never fabricates the gap bar.
    bars, digest = load_snapshot_bars(root)
    dates = [row["date"] for row in bars[SYMBOL]]
    assert dates == ["2024-01-01", "2024-01-02", "2024-01-04", "2024-01-05"]
    assert "2024-01-03" not in dates
    assert digest == hashlib.sha256(before[0]).hexdigest()


def test_duplicate_bar_fails_closed_without_double_count(tmp_path):
    root = _snapshot(tmp_path)
    payload = _bars(root)
    duplicate = dict(payload[SYMBOL][1])  # 2024-01-02
    payload[SYMBOL].insert(2, duplicate)
    _write_bars(root, payload)
    _repin(root)
    with pytest.raises(ValueError, match="duplicate bar date: 2024-01-02"):
        qualify_snapshot(root, as_of_ms=_ms(CUTOFF))
    # Build path rejects duplicate input before writing any snapshot bytes.
    dup_root = tmp_path / "build-dup"
    with pytest.raises(ValueError, match="duplicate bar dates"):
        build_snapshot(_klines() + [_klines()[1]], dup_root, fetched_at="x")
    assert not dup_root.exists()


def test_revised_bar_under_existing_pin_fails_closed(tmp_path):
    root = _snapshot(tmp_path)
    original_manifest = json.loads((root / "manifest.json").read_text())
    payload = _bars(root)
    target = payload[SYMBOL][2]  # 2024-01-03
    assert target["date"] == "2024-01-03" and target["adj_close"] == "101.0"
    target["adj_close"] = "101.5"  # changed value, same timestamp, valid price range
    _write_bars(root, payload)
    with pytest.raises(ValueError, match="does not match manifest"):
        qualify_snapshot(root, as_of_ms=_ms(CUTOFF))
    # The raw loader has no manifest-pin check: it returns the revised value
    # together with a digest that differs from the pinned manifest hash.
    bars, digest = load_snapshot_bars(root)
    revised = bars[SYMBOL][2]
    assert revised["date"] == "2024-01-03"
    assert revised["adj_close"] == Decimal("101.5")
    assert digest != original_manifest["bars_sha256"]


def test_repinned_same_timestamp_revision_requires_new_pin_identity(tmp_path):
    root = _snapshot(tmp_path)
    old_hash = json.loads((root / "manifest.json").read_text())["bars_sha256"]
    payload = _bars(root)
    payload[SYMBOL][2]["adj_close"] = "101.5"
    _write_bars(root, payload)
    new_hash = _repin(root)
    assert new_hash != old_hash
    report = qualify_snapshot(root, as_of_ms=_ms(CUTOFF))
    # An explicitly re-pinned snapshot is a new hash identity; nothing in the
    # report distinguishes it as a revision beyond the changed digest.
    assert report.verdict == "QUALIFIED"
    assert report.snapshot_hash == new_hash
    assert report.rows == 5
    assert (report.start_date, report.end_date) == ("2024-01-01", "2024-01-05")


@pytest.mark.parametrize("missing", ["bars.json", "manifest.json"])
def test_missing_source_file_fails_closed_without_partial_report(tmp_path, missing):
    root = _snapshot(tmp_path)
    (root / missing).unlink()
    with pytest.raises(ValueError, match="snapshot is missing bars.json or manifest.json"):
        qualify_snapshot(root, as_of_ms=_ms(CUTOFF))
    if missing == "bars.json":
        with pytest.raises(FileNotFoundError):
            load_snapshot_bars(root)


def test_missing_snapshot_directory_fails_closed(tmp_path):
    root = tmp_path / "absent"
    with pytest.raises(ValueError, match="snapshot is missing bars.json or manifest.json"):
        qualify_snapshot(root, as_of_ms=_ms(CUTOFF))
    with pytest.raises(FileNotFoundError):
        load_snapshot_bars(root)


def test_build_source_fault_leaves_no_partial_snapshot(tmp_path):
    klines = _klines()
    klines[2] = klines[2][:11]  # truncated kline row
    root = tmp_path / "partial"
    with pytest.raises(ValueError, match="12 fields"):
        build_snapshot(klines, root, fetched_at="x")
    assert not root.exists()


def test_rate_limited_checksum_fetch_fails_fast_without_retry_or_fallback(monkeypatch):
    calls: list[tuple[str, float | None]] = []

    def fake_urlopen(url: str, timeout: float | None = None):
        calls.append((url, timeout))
        raise HTTPError(url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(btc_spot, "urlopen", fake_urlopen)
    with pytest.raises(HTTPError) as excinfo:
        fetch_month(2024, 1)
    assert excinfo.value.code == 429
    # Current contract: one bounded attempt per URL, timeout=60, no retry loop
    # and no fallback to the public klines API.
    assert len(calls) == 1
    assert calls[0][0].endswith("BTCUSDT-1d-2024-01.zip.CHECKSUM")
    assert calls[0][1] == 60


def test_rate_limited_archive_fetch_fails_fast_after_checksum(monkeypatch):
    calls: list[tuple[str, float | None]] = []

    def fake_urlopen(url: str, timeout: float | None = None):
        calls.append((url, timeout))
        if url.endswith(".CHECKSUM"):
            return io.BytesIO(b"0" * 64 + b"  BTCUSDT-1d-2024-01.zip\n")
        raise HTTPError(url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(btc_spot, "urlopen", fake_urlopen)
    with pytest.raises(HTTPError) as excinfo:
        fetch_month(2024, 1)
    assert excinfo.value.code == 429
    assert len(calls) == 2
    assert calls[0][0].endswith(".CHECKSUM")
    assert calls[1][0].endswith(".zip")
    assert [timeout for _, timeout in calls] == [60, 60]


def test_checksum_mismatch_fails_closed_before_parsing(monkeypatch):
    calls: list[str] = []

    def fake_urlopen(url: str, timeout: float | None = None):
        calls.append(url)
        if url.endswith(".CHECKSUM"):
            return io.BytesIO(b"f" * 64 + b"  BTCUSDT-1d-2024-01.zip\n")
        return io.BytesIO(b"not-the-archive")

    monkeypatch.setattr(btc_spot, "urlopen", fake_urlopen)
    with pytest.raises(ValueError, match="checksum mismatch"):
        fetch_month(2024, 1)
    assert len(calls) == 2
