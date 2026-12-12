"""Name-only contracts for scripts/check_provider_credentials.py.

All credentials are synthetic. The point of every test: a fake secret value
never appears in output, presence is reported by name only, and no smoke
network call happens without the double opt-in (``--smoke`` + env flag).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import check_provider_credentials as preflight

FAKE_GOOGLE = "fake-google-key-do-not-print-001"
FAKE_GEMINI = "fake-gemini-key-do-not-print-002"
FAKE_OPENCODE = "fake-opencode-key-do-not-print-003"
FAKES = (FAKE_GOOGLE, FAKE_GEMINI, FAKE_OPENCODE)


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "secrets.env"
    path.write_text(text, encoding="utf-8")
    return path


def _assert_no_values(text: str) -> None:
    for fake in FAKES:
        assert fake not in text


def test_file_presence_is_name_only(tmp_path, capsys):
    secrets = _write(
        tmp_path,
        f"GOOGLE_API_KEY={FAKE_GOOGLE}\nGEMINI_API_KEY=\nLITELLM_MASTER_KEY=synthetic\n",
    )
    rc = preflight.main(["--secrets", str(secrets)], environ={})
    out = capsys.readouterr().out
    assert rc == 0
    assert "google_ai_studio GOOGLE_API_KEY PRESENT scope=litellm registered=yes" in out
    assert "google_ai_studio GEMINI_API_KEY ABSENT" in out
    assert "opencode_console OPENCODE_API_KEY ABSENT" in out
    assert "registered=no" in out
    _assert_no_values(out)


def test_environment_presence_is_name_only(capsys):
    rc = preflight.main(
        ["--secrets", "does-not-exist.env"],
        environ={"GEMINI_API_KEY": FAKE_GEMINI},
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "google_ai_studio GEMINI_API_KEY PRESENT" in out
    assert "source=environment" in out
    _assert_no_values(out)


def test_unregistered_opencode_name_in_file_reported_fail_closed(tmp_path, capsys):
    # Storing OPENCODE_API_KEY today breaks the strict inventory parse; the
    # preflight must still report presence by name, flag it unregistered,
    # and never print the value.
    secrets = _write(
        tmp_path,
        f"GOOGLE_API_KEY={FAKE_GOOGLE}\nOPENCODE_API_KEY={FAKE_OPENCODE}\n",
    )
    rc = preflight.main(["--secrets", str(secrets)], environ={})
    out = capsys.readouterr().out
    assert rc == 0
    assert "opencode_console OPENCODE_API_KEY PRESENT" in out
    assert "registered=no" in out
    assert "registry-change-required" in out
    _assert_no_values(out)


def test_absent_file_reports_all_absent(capsys):
    rc = preflight.main(["--secrets", "does-not-exist.env"], environ={})
    out = capsys.readouterr().out
    assert rc == 0
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "OPENCODE_API_KEY"):
        assert f"{name} ABSENT" in out
    _assert_no_values(out)


def test_smoke_without_env_flag_makes_no_call(tmp_path, capsys):
    secrets = _write(tmp_path, f"GOOGLE_API_KEY={FAKE_GOOGLE}\n")
    calls: list[str] = []

    def transport(url, headers, timeout):
        calls.append(url)
        return 200, {}

    rc = preflight.main(["--secrets", str(secrets), "--smoke"], environ={}, transport=transport)
    out = capsys.readouterr().out
    assert rc == 0
    assert calls == []
    assert "smoke=NOT_RUN" in out
    _assert_no_values(out)


def test_google_smoke_behind_flag_prints_status_and_ids_only(tmp_path, capsys):
    secrets = _write(tmp_path, f"GOOGLE_API_KEY={FAKE_GOOGLE}\n")
    seen: dict[str, object] = {}

    def transport(url, headers, timeout):
        seen.update(url=url, headers=dict(headers))
        return 200, {
            "models": [
                {"name": "models/gemma-4-31b-it"},
                {"name": "models/gemini-3.5-flash"},
                {"name": "models/text-embedding-004"},
            ]
        }

    rc = preflight.main(
        ["--secrets", str(secrets), "--smoke", "--provider", "google"],
        environ={preflight.SMOKE_ENV_FLAG: "1"},
        transport=transport,
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert seen["url"] == preflight.GOOGLE_MODELS_URL
    assert seen["headers"]["x-goog-api-key"] == FAKE_GOOGLE  # header only, never printed
    assert "status=200" in out
    assert "gemma-4-31b-it" in out and "gemini-3.5-flash" in out
    assert "text-embedding-004" not in out
    _assert_no_values(out)


def test_opencode_smoke_refuses_until_registered(capsys):
    calls: list[str] = []

    def transport(url, headers, timeout):
        calls.append(url)
        return 200, {}

    rc = preflight.main(
        ["--secrets", "does-not-exist.env", "--smoke", "--provider", "opencode"],
        environ={preflight.SMOKE_ENV_FLAG: "1", "OPENCODE_API_KEY": FAKE_OPENCODE},
        transport=transport,
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert calls == []
    assert "opencode_console smoke=NOT_RUN" in out
    assert "not-registered" in out
    _assert_no_values(out)
