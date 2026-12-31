"""I5-LINEAGE BTCUSDT/ETHUSDT provenance manifest: pins, links, catalogue schema."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from advisorai.lake.catalogue import CatalogueEntry

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_i5_crypto_lineage_manifest.py"
MANIFEST = ROOT / "docs" / "evidence" / "i5-lineage-btc-eth-manifest-2026-12-29.json"

BTC_SHA = "1ee07b5b24a5640da47e8be89964daf63a9bee86e18e8488fbf7136a10e53dce"
ETH_SHA = "e05980989827b01b4c9a000216f4e543116b3f5146113d39ce75e2a73bc3ab67"


def _load_builder():
    spec = importlib.util.spec_from_file_location("i5_crypto_lineage_builder", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_manifest_matches_builder_output() -> None:
    builder = _load_builder()
    assert builder.render(builder.build_manifest()) == MANIFEST.read_text(encoding="utf-8")


def test_manifest_pins_evidence_and_never_fabricates_raw_hashes() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["item"] == "I5-LINEAGE"
    assert manifest["network_used"] is False
    btc = manifest["symbols"]["BTCUSDT"]
    eth = manifest["symbols"]["ETHUSDT"]
    assert btc["hashes"]["normalized_bars_sha256"] == BTC_SHA
    assert eth["hashes"]["normalized_bars_sha256"] == ETH_SHA
    for record in (btc, eth):
        hashes = record["hashes"]
        # Raw archive and manifest-file bytes were not retained here: must stay null.
        assert hashes["raw_archive_sha256"] is None
        assert hashes["snapshot_manifest_file_sha256"] is None
        assert len(hashes["normalized_bars_sha256"]) == 64
        assert record["qualification"]["verdict"] == "QUALIFIED"
        report = record["qualification"]["report"]
        assert report["snapshot_hash"] == hashes["normalized_bars_sha256"]
        statuses = {link["status"] for link in record["lineage_links"]}
        assert "evidence_backed" in statuses
        assert any("declared" in status for status in statuses)
        assert record["field_provenance"]["snapshot_bars_bytes_on_disk_here"] == "absent"
        assert record["field_provenance"]["raw_archive_bytes_and_hash"] == "not_retained"

    # Evidence-backed source records agree with committed evidence files.
    handoff = (ROOT / "docs" / "plans" / "btc-input-qualification-evidence.md").read_text()
    assert f"bars_sha256={BTC_SHA}" in handoff
    i1_eth = json.loads(
        (ROOT / "docs" / "evidence" / "i1-ethusdt-2026-12-29.json").read_text()
    )
    assert i1_eth["snapshot_manifest"]["bars_sha256"] == ETH_SHA
    assert i1_eth["snapshot_manifest"]["qualification"]["verdict"] == "QUALIFIED"

    # Archive URL expansion: 110 months, deterministic digest, templates match module.
    for symbol, record in (("BTCUSDT", btc), ("ETHUSDT", eth)):
        source = record["source"]
        pairs = _load_builder()._archive_pairs(symbol)
        assert len(pairs) == 110
        assert source["archive_range"]["month_count"] == 110
        expected = hashlib.sha256(
            json.dumps(pairs, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        assert source["archive_range"]["expanded_url_pairs_sha256"] == expected
        assert source["zip_url_template"].replace("{symbol}", symbol).startswith(
            "https://data.binance.vision/data/spot/monthly/klines/"
        )
        assert source["checksum_url_template"].endswith(".zip.CHECKSUM")


def test_catalogue_projection_validates_but_is_not_falsely_registered() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for symbol in ("BTCUSDT", "ETHUSDT"):
        projection = manifest["symbols"][symbol]["catalogue_projection"]
        assert projection["catalogue_schema"] == "advisorai.storage-catalogue.v1"
        assert projection["registration_status"] == "NOT_REGISTERED"
        entry = CatalogueEntry.from_dict(projection["entry"])
        assert entry.sha256 == manifest["symbols"][symbol]["hashes"]["normalized_bars_sha256"]
        assert entry.tickers == (symbol,)
        assert entry.version == "v1"
        assert projection["entry"]["source_path"] is None


def test_cli_emits_identical_manifest() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == MANIFEST.read_text(encoding="utf-8")
