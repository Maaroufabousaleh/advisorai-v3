from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from scripts.qualify_rclone_archive import (
    _parser,
    _raw_listing,
    _raw_listing_outcome,
    _raw_result,
)

REMOTE = "raw:"
ENV = {"RCLONE_CONFIG": "/tmp/rclone.conf"}
KEY = "phase0-rclone/run/qualification-payload.bin"
SOURCE_FILENAME = "qualification-payload.bin"


def test_raw_listing_uses_qualification_timeout_and_sanitizes_output():
    calls: list[tuple[list[str], dict[str, object]]] = []

    def recorder(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout=b"encrypted/path\n")

    listing = _raw_listing(
        "raw:",
        {"RCLONE_CONFIG": "/tmp/rclone.conf"},
        recorder,
        timeout_seconds=180.0,
    )

    assert listing == {"encrypted/path"}
    assert calls[0][1]["timeout"] == 180.0
    assert calls[0][0] == [
        "rclone",
        "lsf",
        "--recursive",
        "--files-only",
        "--format",
        "p",
        "raw:",
    ]


class RecordingRunner:
    """Offline fake of ``rclone lsf`` over a synthetic raw-remote file tree."""

    def __init__(
        self,
        files: set[str],
        *,
        remote: str = REMOTE,
        directories: set[str] | None = None,
        failures: set[str] | None = None,
        timeouts: set[str] | None = None,
        outputs: dict[str, bytes] | None = None,
        raises: dict[str, BaseException] | None = None,
    ) -> None:
        self.files = set(files)
        self.remote = remote
        self.directories = set(directories or ())
        self.failures = set(failures or ())
        self.timeouts = set(timeouts or ())
        self.outputs = dict(outputs or {})
        self.raises = dict(raises or {})
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        target = args[-1]
        if target in self.raises:
            raise self.raises[target]
        if target in self.timeouts:
            raise subprocess.TimeoutExpired(args, timeout=kwargs.get("timeout", 1))
        if target in self.failures:
            return SimpleNamespace(
                returncode=1,
                stdout=(
                    b"plaintext qualification-payload.bin provider secret output\n"
                ),
            )
        if target in self.outputs:
            return SimpleNamespace(returncode=0, stdout=self.outputs[target])
        relative = target[len(self.remote) :].strip("/")
        if "--recursive" in args:
            prefix = f"{relative}/" if relative else ""
            listed = sorted(
                path[len(prefix) :] for path in self.files if path.startswith(prefix)
            )
        else:
            prefix = f"{relative}/" if relative else ""
            direct: set[str] = set()
            for path in self.files:
                if prefix and not path.startswith(prefix):
                    continue
                rest = path[len(prefix) :]
                if not rest:
                    continue
                if "/" in rest:
                    direct.add(rest.split("/", 1)[0] + "/")
                else:
                    direct.add(rest)
            for directory in self.directories:
                if prefix and not directory.startswith(prefix):
                    continue
                rest = directory[len(prefix) :]
                if not rest:
                    continue
                direct.add(rest.split("/", 1)[0] + "/")
            listed = sorted(direct)
        payload = "".join(f"{line}\n" for line in listed).encode()
        return SimpleNamespace(returncode=0, stdout=payload)


def test_recursive_raw_listing_is_default_and_shallow_is_explicit():
    default_args = _parser().parse_args([])
    assert default_args.raw_listing_mode == "recursive"
    shallow_args = _parser().parse_args(["--raw-listing-mode", "shallow"])
    assert shallow_args.raw_listing_mode == "shallow"
    with pytest.raises(SystemExit):
        _parser().parse_args(["--raw-listing-mode", "bogus"])

    recursive_runner = RecordingRunner({"opaque/existing.bin"})
    outcome = _raw_listing_outcome(
        REMOTE,
        ENV,
        recursive_runner,
        timeout_seconds=180.0,
    )
    assert outcome.mode == "recursive"
    assert outcome.failure_class is None
    assert outcome.entries == {"opaque/existing.bin"}
    assert recursive_runner.calls[0][0] == [
        "rclone",
        "lsf",
        "--recursive",
        "--files-only",
        "--format",
        "p",
        REMOTE,
    ]

    with pytest.raises(ValueError):
        _raw_listing_outcome(
            REMOTE,
            ENV,
            RecordingRunner({"opaque/existing.bin"}),
            timeout_seconds=180.0,
            mode="bogus",
        )


def test_shallow_raw_listing_matches_recursive_on_synthetic_tree():
    before_files = {
        "root.bin",
        "opaque/existing.bin",
        "opaque/nested/older.bin",
    }
    after_files = before_files | {
        "opaque/new.bin",
        "opaque/nested/deeper/new.bin",
    }
    recursive_before_runner = RecordingRunner(before_files)
    recursive_after_runner = RecordingRunner(after_files)
    shallow_before_runner = RecordingRunner(before_files)
    shallow_after_runner = RecordingRunner(after_files)

    recursive_before = _raw_listing_outcome(
        REMOTE, ENV, recursive_before_runner, timeout_seconds=180.0
    )
    recursive_after = _raw_listing_outcome(
        REMOTE, ENV, recursive_after_runner, timeout_seconds=180.0
    )
    shallow_before = _raw_listing_outcome(
        REMOTE,
        ENV,
        shallow_before_runner,
        timeout_seconds=180.0,
        mode="shallow",
    )
    shallow_after = _raw_listing_outcome(
        REMOTE,
        ENV,
        shallow_after_runner,
        timeout_seconds=180.0,
        mode="shallow",
    )

    assert recursive_before.entries == before_files
    assert shallow_before.entries == before_files
    assert recursive_after.entries == after_files
    assert shallow_after.entries == after_files
    assert (
        recursive_after.entries - recursive_before.entries
        == shallow_after.entries - shallow_before.entries
        == {"opaque/new.bin", "opaque/nested/deeper/new.bin"}
    )

    shallow_calls = shallow_before_runner.calls + shallow_after_runner.calls
    assert shallow_calls
    for args, kwargs in shallow_calls:
        assert "--recursive" not in args
        assert args[:5] == ["rclone", "lsf", "--max-depth", "1", "--format"]
        assert kwargs["timeout"] == 180.0
    assert shallow_before.command_count == len(shallow_before_runner.calls)
    assert shallow_after.command_count == len(shallow_after_runner.calls)

    recursive_result = _raw_result(
        recursive_before.entries,
        recursive_after.entries,
        source_filename=SOURCE_FILENAME,
        key=KEY,
    )
    shallow_result = _raw_result(
        shallow_before.entries,
        shallow_after.entries,
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )
    assert recursive_result["status"] == "passed"
    assert shallow_result["status"] == "passed"
    assert shallow_result["mode"] == "shallow"
    assert shallow_result["new_object_count"] == 2


def test_shallow_listing_verifies_opaque_object_without_plaintext_leak():
    before_files = {"opaque/existing.bin"}
    after_files = before_files | {"opaque/7d3f9a-encrypted-object"}
    before = _raw_listing_outcome(
        REMOTE,
        ENV,
        RecordingRunner(before_files),
        timeout_seconds=180.0,
        mode="shallow",
    )
    after = _raw_listing_outcome(
        REMOTE,
        ENV,
        RecordingRunner(after_files),
        timeout_seconds=180.0,
        mode="shallow",
    )
    result = _raw_result(
        before.entries,
        after.entries,
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )

    assert result["status"] == "passed"
    assert result["new_object_count"] == 1
    assert result["plaintext_filename_exposed"] is False
    assert result["plaintext_key_exposed"] is False
    serialized = json.dumps(result)
    assert SOURCE_FILENAME not in serialized
    assert KEY not in serialized

    filename_leak = _raw_result(
        before_files,
        before_files | {SOURCE_FILENAME},
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )
    assert filename_leak["status"] == "failed"
    assert filename_leak["failure_class"] == "plaintext_exposed"
    key_leak = _raw_result(
        before_files,
        before_files | {KEY},
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )
    assert key_leak["status"] == "failed"
    assert key_leak["failure_class"] == "plaintext_exposed"


@pytest.mark.parametrize(
    ("runner_kwargs", "expected_class"),
    [
        ({"timeouts": {REMOTE}}, "timeout"),
        ({"failures": {REMOTE}}, "provider_command_failed"),
        ({"raises": {REMOTE: FileNotFoundError("rclone")}}, "rclone_not_installed"),
        ({"raises": {REMOTE: OSError("process failure")}}, "process_error"),
    ],
)
def test_shallow_listing_errors_and_timeouts_are_sanitized_failures(
    runner_kwargs, expected_class
):
    runner = RecordingRunner({"opaque/existing.bin"}, **runner_kwargs)
    outcome = _raw_listing_outcome(
        REMOTE,
        ENV,
        runner,
        timeout_seconds=7.5,
        mode="shallow",
    )
    assert outcome.entries is None
    assert outcome.failure_class == expected_class
    assert (
        _raw_listing(
            REMOTE,
            ENV,
            RecordingRunner({"opaque/existing.bin"}, **runner_kwargs),
            timeout_seconds=7.5,
            mode="shallow",
        )
        is None
    )
    assert all(call[1]["timeout"] == 7.5 for call in runner.calls)

    result = _raw_result(
        None,
        {"opaque/new.bin"},
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
        before_failure_class=outcome.failure_class,
    )
    assert result["status"] == "failed"
    assert result["listing_available"] is False
    assert result["failure_class"] == expected_class
    serialized = json.dumps(result)
    assert SOURCE_FILENAME not in serialized
    assert "provider secret output" not in serialized


def test_incomplete_shallow_listing_never_passes():
    files = {
        "opaque/existing.bin",
        "opaque/nested/deeper/new.bin",
    }
    depth_runner = RecordingRunner(files)
    depth_outcome = _raw_listing_outcome(
        REMOTE,
        ENV,
        depth_runner,
        timeout_seconds=180.0,
        mode="shallow",
        max_depth=1,
    )
    assert depth_outcome.entries is None
    assert depth_outcome.failure_class == "listing_depth_exceeded"

    budget_runner = RecordingRunner(files)
    budget_outcome = _raw_listing_outcome(
        REMOTE,
        ENV,
        budget_runner,
        timeout_seconds=180.0,
        mode="shallow",
        max_directories=1,
    )
    assert budget_outcome.entries is None
    assert budget_outcome.failure_class == "listing_budget_exceeded"

    before = _raw_listing_outcome(
        REMOTE,
        ENV,
        RecordingRunner(files),
        timeout_seconds=180.0,
        mode="shallow",
    )
    partial_runner = RecordingRunner(files, failures={"raw:opaque"})
    after = _raw_listing_outcome(
        REMOTE,
        ENV,
        partial_runner,
        timeout_seconds=180.0,
        mode="shallow",
    )
    assert after.entries is None
    assert after.failure_class == "provider_command_failed"
    assert partial_runner.calls

    result = _raw_result(
        before.entries,
        after.entries,
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
        before_failure_class=before.failure_class,
        after_failure_class=after.failure_class,
    )
    assert result["status"] == "failed"
    assert result["listing_available"] is False
    assert result["failure_class"] == "provider_command_failed"


def test_empty_or_unchanged_listing_never_passes():
    recursive_empty = _raw_listing_outcome(
        REMOTE,
        ENV,
        RecordingRunner(set()),
        timeout_seconds=180.0,
    )
    assert recursive_empty.entries is None
    assert recursive_empty.failure_class == "empty_listing"

    shallow_empty = _raw_listing_outcome(
        REMOTE,
        ENV,
        RecordingRunner(set()),
        timeout_seconds=180.0,
        mode="shallow",
    )
    assert shallow_empty.entries is None
    assert shallow_empty.failure_class == "empty_listing"

    empty_result = _raw_result(
        set(),
        {"opaque/new.bin"},
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )
    assert empty_result["status"] == "failed"
    assert empty_result["failure_class"] == "empty_listing"

    unchanged_result = _raw_result(
        {"opaque/existing.bin"},
        {"opaque/existing.bin"},
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )
    assert unchanged_result["status"] == "failed"
    assert unchanged_result["failure_class"] == "no_new_object"


def test_shallow_listing_allows_empty_subdirectories():
    before_files = {"opaque/existing.bin", "opaque/nested/older.bin"}
    after_files = before_files | {"opaque/new.bin"}
    directories = {"empty", "opaque/empty", "opaque/nested/empty"}
    before_runner = RecordingRunner(before_files, directories=directories)
    after_runner = RecordingRunner(after_files, directories=directories)

    before = _raw_listing_outcome(
        REMOTE,
        ENV,
        before_runner,
        timeout_seconds=180.0,
        mode="shallow",
    )
    after = _raw_listing_outcome(
        REMOTE,
        ENV,
        after_runner,
        timeout_seconds=180.0,
        mode="shallow",
    )

    assert before.failure_class is None
    assert after.failure_class is None
    assert before.entries == before_files
    assert after.entries == after_files
    listed_targets = {args[-1] for args, _ in before_runner.calls}
    assert {"raw:empty", "raw:opaque/empty", "raw:opaque/nested/empty"} <= listed_targets

    result = _raw_result(
        before.entries,
        after.entries,
        source_filename=SOURCE_FILENAME,
        key=KEY,
        mode="shallow",
    )
    assert result["status"] == "passed"
    assert result["new_object_count"] == 1

    recursive_parity = _raw_listing_outcome(
        REMOTE,
        ENV,
        RecordingRunner(after_files, directories=directories),
        timeout_seconds=180.0,
    )
    assert recursive_parity.entries == after_files
