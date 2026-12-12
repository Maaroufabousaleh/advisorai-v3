"""Name-only provider credential preflight (never prints values, no auto-call).

Default run reads the operator inventory *by name only* through
``CredentialResolver`` (parsed, never sourced) plus the process environment,
and prints one ``PRESENT``/``ABSENT`` line per provider env name. No network
call is made and no secret value reaches stdout/stderr.

Registered today (verified in ``src/advisorai/config/secrets.py``):

- Google AI Studio (Gemini/Gemma direct): ``GOOGLE_API_KEY`` (preferred) or
  ``GEMINI_API_KEY`` (the ``GeminiGatewayAdapter.from_resolver`` default),
  both in the single ``LITELLM`` credential scope.
- OpenCode Console: ``OPENCODE_API_KEY`` is registered in the single
  ``OPENCODE_CONSOLE`` credential scope (not ``DIRECT_LLM``/``LITELLM``), so
  ``CredentialResolver`` resolves it only under that scope and strict parsing
  accepts it — see ``docs/runbooks/provider-credential-packets-2026-12-11.md``.

OpenCode Go is a subscription entitlement, not an env var; it is reported
as a manual Console check, never inferred from a key name.

First-call smokes are opt-in twice over: pass ``--smoke`` *and* set
``ADVISORAI_RUN_PROVIDER_SMOKE=1``. A smoke only performs catalogue GETs
(Google ``/v1beta/models``; OpenCode ``/inference/v1/models`` and, for Go,
``/inference/go/v1/models`` + ``/usage`` status) and prints HTTP status and
model ids/counts only — no inference call, no prompt, no key.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from advisorai.config import (
    CREDENTIAL_SCOPES,
    KNOWN_ENV_NAMES,
    CredentialResolver,
    CredentialScope,
    parse_env_text,
)

SMOKE_ENV_FLAG = "ADVISORAI_RUN_PROVIDER_SMOKE"
GOOGLE_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
OPENCODE_MODELS_URL = "https://opencode.ai/inference/v1/models"
OPENCODE_GO_MODELS_URL = "https://opencode.ai/inference/go/v1/models"
OPENCODE_GO_USAGE_URL = "https://opencode.ai/inference/go/v1/usage"

# Transport: (url, headers, timeout) -> (status, parsed_json_or_None).
Transport = Callable[[str, Mapping[str, str], float], tuple[int, Any]]


@dataclass(frozen=True, slots=True)
class NameStatus:
    provider: str
    name: str
    present: bool
    registered: bool
    scope: str
    source: str  # scope | environment | file-name-only | absent

    def line(self) -> str:
        status = "PRESENT" if self.present else "ABSENT"
        note = "" if self.registered else " note=registry-change-required-before-storing"
        return (
            f"{self.provider} {self.name} {status} scope={self.scope} "
            f"registered={'yes' if self.registered else 'no'} source={self.source}{note}"
        )


def _registered(name: str) -> bool:
    return name in KNOWN_ENV_NAMES and any(name in names for names in CREDENTIAL_SCOPES.values())


def _scope_label(name: str) -> str:
    for scope, names in CREDENTIAL_SCOPES.items():
        if name in names:
            return scope.value
    return "none"


def _file_values(path: Path | None) -> tuple[dict[str, str], str]:
    """Return (name -> nonempty, file_state) without ever exposing values."""
    if path is None or not path.is_file():
        return {}, "absent"
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}, "unreadable"
    try:
        parsed = parse_env_text(raw, strict=True)
        return {k: v for k, v in parsed.items() if v.strip()}, "parsed"
    except ValueError:
        # An unregistered name (e.g. OPENCODE_API_KEY added early) fails the
        # strict parse for the *whole* file. Fall back to a name-only scan
        # so presence is still reported; values are only tested for
        # non-emptiness and never printed.
        try:
            parsed = parse_env_text(raw, strict=False)
        except ValueError:
            return {}, "malformed"
        return {k: v for k, v in parsed.items() if v.strip()}, "name-only-unregistered-present"


def check_names(
    secrets_path: Path | None,
    environ: Mapping[str, str],
) -> tuple[list[NameStatus], str]:
    file_values, file_state = _file_values(secrets_path)
    file_present = set(file_values)

    # Registered names: prove presence through the one-scope resolver when
    # the strict inventory parses; otherwise fall back to the name scan.
    scoped_present: set[str] = set()
    if file_state == "parsed" and secrets_path is not None:
        resolver = CredentialResolver.from_env_file(secrets_path)
        for scope, name in (
            (CredentialScope.LITELLM, "GOOGLE_API_KEY"),
            (CredentialScope.LITELLM, "GEMINI_API_KEY"),
            (CredentialScope.OPENCODE_CONSOLE, "OPENCODE_API_KEY"),
        ):
            if resolver.get(scope, name):
                scoped_present.add(name)

    statuses: list[NameStatus] = []
    specs = (
        ("google_ai_studio", "GOOGLE_API_KEY"),
        ("google_ai_studio", "GEMINI_API_KEY"),
        ("opencode_console", "OPENCODE_API_KEY"),
    )
    for provider, name in specs:
        registered = _registered(name)
        env_present = bool(environ.get(name, "").strip())
        if registered and name in scoped_present:
            statuses.append(
                NameStatus(provider, name, True, registered, _scope_label(name), "scope")
            )
        elif env_present:
            statuses.append(
                NameStatus(provider, name, True, registered, _scope_label(name), "environment")
            )
        elif name in file_present:
            source = "scope" if registered and file_state == "parsed" else "file-name-only"
            if registered and file_state == "parsed":
                source = "scope"
            statuses.append(
                NameStatus(provider, name, True, registered, _scope_label(name), source)
            )
        else:
            statuses.append(
                NameStatus(provider, name, False, registered, _scope_label(name), "absent")
            )
    return statuses, file_state


def _urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Any]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        status = int(exc.code)
    try:
        return status, json.loads(body) if body.strip() else None
    except json.JSONDecodeError:
        return status, None


def _model_ids(payload: Any) -> list[str]:
    if not isinstance(payload, Mapping):
        return []
    models = payload.get("models") or payload.get("data") or []
    ids: list[str] = []
    if isinstance(models, list):
        for entry in models:
            if isinstance(entry, Mapping):
                raw = entry.get("id") or entry.get("name") or ""
                text = str(raw).strip()
                if text:
                    ids.append(text.removeprefix("models/"))
    return ids


def _google_key(secrets_path: Path | None, environ: Mapping[str, str]) -> str | None:
    # Preferred GOOGLE_API_KEY, then GEMINI_API_KEY; file (LITELLM scope)
    # first, then environment. Values stay in-process (header only).
    candidates: list[str] = []
    if secrets_path is not None and secrets_path.is_file():
        try:
            resolver = CredentialResolver.from_env_file(secrets_path)
            for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
                value = resolver.get(CredentialScope.LITELLM, name)
                if value:
                    candidates.append(value)
        except Exception:
            pass
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
        value = environ.get(name, "")
        if value.strip():
            candidates.append(value)
    return candidates[0] if candidates else None


def smoke_google(
    secrets_path: Path | None,
    environ: Mapping[str, str],
    transport: Transport,
) -> str:
    key = _google_key(secrets_path, environ)
    if not key:
        return "google_ai_studio smoke=NOT_RUN reason=no-google-key-present-by-name"
    status, payload = transport(
        GOOGLE_MODELS_URL, {"x-goog-api-key": key, "Accept": "application/json"}, 10.0
    )
    ids = sorted(m for m in _model_ids(payload) if "gemma" in m.lower() or "gemini" in m.lower())
    joined = ",".join(ids) if ids else "none"
    return f"google_ai_studio smoke=GET /v1beta/models status={status} gemini_gemma_ids={joined}"


def smoke_opencode(
    environ: Mapping[str, str],
    transport: Transport,
    secrets_path: Path | None = None,
) -> str:
    # Fail closed: only the OPENCODE_CONSOLE scope may read the name, via
    # CredentialResolver (inventory file first, then environment filtered to
    # that one name). Catalogue GETs only; the caller gates double opt-in.
    if not _registered("OPENCODE_API_KEY"):
        return (
            "opencode_console smoke=NOT_RUN "
            "reason=OPENCODE_API_KEY-not-registered-in-CredentialResolver"
        )
    key: str | None = None
    if secrets_path is not None and secrets_path.is_file():
        try:
            key = CredentialResolver.from_env_file(secrets_path).get(
                CredentialScope.OPENCODE_CONSOLE, "OPENCODE_API_KEY"
            )
        except Exception:
            key = None
    if not key:
        env_key = environ.get("OPENCODE_API_KEY", "")
        if env_key.strip():
            key = CredentialResolver.from_mapping({"OPENCODE_API_KEY": env_key}).get(
                CredentialScope.OPENCODE_CONSOLE, "OPENCODE_API_KEY"
            )
    if not key:
        return "opencode_console smoke=NOT_RUN reason=no-opencode-key-present-by-name"
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    status, payload = transport(OPENCODE_MODELS_URL, headers, 10.0)
    count = len(_model_ids(payload))
    go_status, _ = transport(OPENCODE_GO_MODELS_URL, headers, 10.0)
    usage_status, _ = transport(OPENCODE_GO_USAGE_URL, headers, 10.0)
    return (
        f"opencode_console smoke=GET /inference/v1/models status={status} model_count={count} "
        f"go_models_status={go_status} go_usage_status={usage_status}"
    )


SUGGESTED_SMOKE_LINES = (
    "suggested_smoke google_ai_studio: ADVISORAI_RUN_PROVIDER_SMOKE=1 PYTHONPATH=src "
    ".venv/bin/python scripts/check_provider_credentials.py --smoke --provider google",
    "suggested_smoke opencode_console: ADVISORAI_RUN_PROVIDER_SMOKE=1 PYTHONPATH=src "
    ".venv/bin/python scripts/check_provider_credentials.py --smoke --provider opencode",
    "suggested_smoke direct_llm_catalogue: ADVISORAI_RUN_MODEL_LIFECYCLE_LIVE=1 PYTHONPATH=src "
    ".venv/bin/python scripts/run_model_lifecycle.py --live   "
    "# existing lifecycle fetch: one GET /models via DIRECT_LLM scope, no inference",
)


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: Transport | None = None,
) -> int:
    env = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--secrets",
        type=Path,
        default=Path(env.get("ADVISORAI_SECRETS_FILE", "secrets.env")),
        help="operator inventory path (parsed by name only, never sourced)",
    )
    parser.add_argument("--smoke", action="store_true", help="run opt-in catalogue smokes")
    parser.add_argument(
        "--provider",
        choices=("google", "opencode", "all"),
        default="all",
        help="limit the smoke to one provider (default: all)",
    )
    args = parser.parse_args(argv)

    statuses, file_state = check_names(args.secrets, env)
    print("provider_credentials_preflight")
    print(f"secrets_file: {args.secrets} ({file_state})")
    for status in statuses:
        print(status.line())
    print(
        "opencode_go subscription=MANUAL_CHECK "
        "note=not-an-env-var verify-in-opencode-console-or-keyed-go-list-after-key-registered"
    )
    disable_free = env.get("OPENCODE_DISABLE_FREE_MODELS", "")
    print(
        "opencode_console OPENCODE_DISABLE_FREE_MODELS "
        f"{'PRESENT' if disable_free.strip() else 'ABSENT'} scope=none registered=no "
        "source=environment (non-secret TUI kill switch)"
    )
    for line in SUGGESTED_SMOKE_LINES:
        print(line)

    if file_state == "malformed":
        print("preflight=ERROR reason=malformed-secrets-file")
        return 1

    if args.smoke:
        if env.get(SMOKE_ENV_FLAG) != "1":
            print(f"smoke=NOT_RUN reason=requires-{SMOKE_ENV_FLAG}=1 (no network call made)")
            return 0
        send: Transport = transport if transport is not None else _urllib_transport
        if args.provider in ("google", "all"):
            print(smoke_google(args.secrets, env, send))
        if args.provider in ("opencode", "all"):
            print(smoke_opencode(env, send, args.secrets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
