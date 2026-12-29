"""FLAGSHIP paper -> code -> experiment demonstrator (bounded, $0).

End-to-end, with honest real/synthetic labels:

1. REAL paper fetch: Moskowitz, Ouellette & Pedersen (2012), "Time series
   momentum", JFE DOI 10.1016/j.jfineco.2011.11.003, via the OpenAlex API
   (no key). A PDF fetch is attempted once; ScienceDirect returns HTTP 403
   (paywall), so the claim used is the OpenAlex abstract only and that
   limitation is recorded on the PaperCard (citation-only use; no full-text
   content use is asserted). Fallback per assignment.
2. REAL HypothesisCard extracted from the abstract claim (persistence of
   1-12 month returns; volatility-scaled positioning), persisted to the
   existing ResearchRegistry (Research Brain) with links.
3. REAL model: pinned upstream Hermes (``muse-ember-1.1:free`` L1 alias via
   the #294 loopback LiteLLM proxy pattern) implements the factor candidate
   ``score(series, calendar, idx)`` in a bubblewrap sandbox. Bounds counted
   and hard-killed: <=15 upstream calls (proxy-log completion count polled
   during the run; breach kills Hermes), <=4 turns, 0 retries, 600s Hermes
   wall, 1200s overall wall. The real key stays in the proxy process only
   (CredentialResolver LITELLM scope, never sourced/printed); the sandbox
   child gets a synthetic dummy key. Egress denial is NOT attested for the
   Hermes phase (loopback to the proxy needs the host net namespace; file
   toolset only) -- recorded, never hidden.
4. Candidate code runs ONLY inside bwrap with NO network
   (``--unshare-all``, no ``--share-net``): an AdvisorAI-side sandbox runner
   imports it there and emits finite scores as data. Host-side, the
   candidate source is AST-validated (pure ``math`` only) but never executed.
5. REAL evaluation on the #276 simple-baselines harness: identical weekly
   next-open accounting, Top20, 5 bps, development folds 2016-2022 only
   (2023+ is CONSUMED and is truncated away before any read here).
   Preregistered gate (unchanged from #276): pooled rank IC >= 0.02 AND a
   majority of folds beat EW-universe buy-and-hold net.
6. Outcome (accept OR reject) is persisted to the Research Brain either
   way; a rejection additionally requires an NR-log entry (see evidence
   doc). Rejection is a valid scientific outcome. No promotion authority.

Gate: requires ``ADVISORAI_RUN_PAPER_CODE=1``.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import secrets as _secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SCHEMA = "advisorai.paper-code-demonstrator/v1"
OPENALEX_WORK_ID = "W3124639629"
OPENALEX_URL = f"https://api.openalex.org/works/{OPENALEX_WORK_ID}"
PAPER_DOI = "10.1016/j.jfineco.2011.11.003"
PDF_URL = "https://www.sciencedirect.com/science/article/pii/S0304405X11002613/pdf"
MAX_UPSTREAM_CALLS = 15
MAX_TURNS = 4
HERMES_WALL_SECONDS = 600
WALL_SECONDS = 1200
EVAL_WALL_SECONDS = 300
PROXY_ALIAS = "hermes-paper-code-free"
UPSTREAM_MODEL = "openrouter/meta/muse-ember-1.1:free"
_NS = "paper-code-demonstrator-v1"

# The operational claim handed to Hermes. Exact, implementable on the daily
# equity universe; volatility scaling is the MOP positioning rule adapted
# cross-sectionally (score ranks names within each weekly signal date).
CANDIDATE_SPEC = (
    "Implement score(series, calendar, idx) -> float | None where series maps "
    "ISO date strings to close prices, calendar is the ordered list of ISO "
    "date strings, and idx is the signal-date index into calendar. "
    "EXACT definition: mom = series[calendar[idx-21]] / series[calendar[idx-252]] - 1, "
    "or None if either close is missing, non-finite, or <= 0. "
    "vol = sample standard deviation (ddof=1) of the 60 daily returns "
    "r_j = series[calendar[j]]/series[calendar[j-1]] - 1 for j = idx-59..idx "
    "(which needs closes at idx-60..idx); if any needed close is missing, "
    "non-finite, or <= 0, or vol <= 0 or non-finite, return None. "
    "Otherwise score = mom / vol. "
    "Constraints: import math only; pure function; no I/O, no network, no "
    "randomness, no time, no globals mutated; return None on insufficient data."
)

_SANDBOX_EVAL_CODE = """
import json, math, sys
sys.path.insert(0, "/sandbox")
from candidate import score
from datetime import datetime, timezone
t0 = datetime.now(timezone.utc).isoformat()
data = json.loads(open("/sandbox/input.json", encoding="utf-8").read())
calendar = data["calendar"]
idx_of = {d: i for i, d in enumerate(calendar)}
out = {}
failures = 0
for sym, series in data["closes"].items():
    row = {}
    for sig in data["signals"]:
        try:
            v = score(series, calendar, idx_of[sig])
        except Exception:
            failures += 1
            continue
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            failures += 1
            continue
        fv = float(v)
        if math.isfinite(fv):
            row[sig] = fv
        else:
            failures += 1
    out[sym] = row
json.dump({"scores": out, "failures": failures, "started_at": t0},
          open("/sandbox/scores.json", "w", encoding="utf-8"))
print("ok")
"""

# v2 counterpart: candidate receives a PIT-sliced FeatureFrame payload
# (plain dict of tuples under MappingProxyType, no row beyond the signal
# idx), exactly as the spawn-subprocess v2 child builds it host-side.
_SANDBOX_EVAL_CODE_V2 = """
import json, math, sys
sys.path.insert(0, "/sandbox")
from candidate import score
from datetime import datetime, timezone
from types import MappingProxyType
t0 = datetime.now(timezone.utc).isoformat()
data = json.loads(open("/sandbox/input.json", encoding="utf-8").read())
frame = data["frame"]
calendar = frame["calendar"]
idx_of = {d: i for i, d in enumerate(calendar)}
symbols = frame["symbols"]
fields = ("open", "high", "low", "close", "volume", "dollar_volume",
          "log_return", "realized_vol_20", "liquidity_20")
out = {s: {} for s in symbols}
failures = 0
for sig in data["signals"]:
    idx = idx_of[sig]
    payload = {
        "version": frame["version"],
        "calendar": tuple(calendar[: idx + 1]),
        "asof": tuple(frame["asof"][: idx + 1]),
        "symbols": tuple(symbols),
        "decision_idx": idx,
    }
    for name in fields:
        payload[name] = MappingProxyType(
            {s: tuple(row[: idx + 1]) for s, row in frame[name].items()}
        )
    payload["ranks"] = MappingProxyType(
        {f: MappingProxyType({s: tuple(row[: idx + 1]) for s, row in rows.items()})
         for f, rows in frame["ranks"].items()}
    )
    assert payload["asof"][-1] == sig  # PIT: no row after decision idx
    fr = MappingProxyType(payload)
    for sym in symbols:
        try:
            v = score(fr, sym, idx)
        except Exception:
            failures += 1
            continue
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            failures += 1
            continue
        fv = float(v)
        if math.isfinite(fv):
            out[sym][sig] = fv
        else:
            failures += 1
json.dump({"scores": out, "failures": failures, "started_at": t0},
          open("/sandbox/scores.json", "w", encoding="utf-8"))
print("ok")
"""


def _uid(kind: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"{_NS}:{kind}")


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def reconstruct_abstract(work: dict) -> str:
    inv = work.get("abstract_inverted_index") or {}
    words = sorted((pos, word) for word, positions in inv.items() for pos in positions)
    return " ".join(word for _, word in words)


def fetch_paper() -> dict:
    """REAL OpenAlex fetch (no key) + one PDF attempt. Returns raw record."""
    req = urllib.request.Request(
        f"{OPENALEX_URL}?mailto=research@advisorai-v3.local",
        headers={"User-Agent": "advisorai-v3/paper-code-demonstrator"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed reviewed host
        raw = resp.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise RuntimeError("openalex_metadata_too_large")
    work = json.loads(raw.decode("utf-8"))
    pdf_record: dict[str, object] = {"attempted_url": PDF_URL}
    try:
        preq = urllib.request.Request(PDF_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(preq, timeout=30) as resp:  # noqa: S310
            head = resp.read(64)
            pdf_record["http_status"] = resp.status
            pdf_record["content_type"] = resp.headers.get_content_type()
            pdf_record["is_pdf"] = head.startswith(b"%PDF")
            if pdf_record["is_pdf"]:
                rest = resp.read(64 * 1024 * 1024)
                pdf_record["sha256"] = _sha256_bytes(head + rest)
                pdf_record["size_bytes"] = len(head) + len(rest)
    except urllib.error.HTTPError as exc:
        pdf_record["http_status"] = exc.code
        pdf_record["error"] = f"HTTPError:{exc.code}"
        pdf_record["is_pdf"] = False
    except Exception as exc:  # recorded, abstract fallback applies
        pdf_record["error"] = type(exc).__name__
        pdf_record["is_pdf"] = False
    abstract = reconstruct_abstract(work)
    return {
        "raw_sha256": _sha256_bytes(raw),
        "raw_size_bytes": len(raw),
        "observed_at": _now().isoformat(),
        "work_id": work.get("id"),
        "doi": (work.get("doi") or "").removeprefix("https://doi.org/") or None,
        "title": work.get("title"),
        "publication_year": work.get("publication_year"),
        "authors": [a["author"]["display_name"] for a in work.get("authorships", [])],
        "abstract": abstract,
        "open_access": work.get("open_access"),
        "pdf_attempt": pdf_record,
    }


def build_paper_card(fetched: dict, *, created_at: datetime):
    from advisorai.research.cards import (
        PaperCard,
        ResearchMetadataProvider,
        ResearchSourceUse,
    )

    abstract = fetched["abstract"]
    first_sentence = abstract.split(". ")[0].strip().removesuffix(".") + "."
    limitations = [
        "Full text not fetched: ScienceDirect PDF attempt did not return a PDF "
        "(see evidence pdf_attempt); claim is abstract-only via OpenAlex.",
        "Citation-only use: no full-text content use asserted or licensed here.",
        "MOP study asset classes are futures; equity adaptation is the "
        "preregistered cross-sectional translation in the HypothesisCard.",
    ]
    if fetched["pdf_attempt"].get("is_pdf"):
        limitations[0] = "Full text PDF fetched and hashed; claim still limited to abstract."
    return PaperCard(
        artifact_id=_uid("paper"),
        created_at=created_at,
        source_url=f"https://openalex.org/{OPENALEX_WORK_ID}",
        title=str(fetched["title"]),
        authors=tuple(fetched["authors"]),
        publication_date=str(fetched["publication_year"]),
        license="unknown",
        requested_use=ResearchSourceUse.CITATION_ONLY,
        source_metadata_provider=ResearchMetadataProvider.OPENALEX_API,
        source_metadata_sha256=fetched["raw_sha256"],
        source_metadata_size_bytes=int(fetched["raw_size_bytes"]),
        source_metadata_observed_at=datetime.fromisoformat(fetched["observed_at"]),
        source_doi=fetched.get("doi"),
        claimed_result=first_sentence,
        limitations=tuple(limitations),
        relevance="Time-series momentum claim operationalized as a volatility-scaled "
        "12-1 month cross-sectional signal on the daily equity universe.",
    )


def build_hypothesis_card(paper_id: UUID, *, created_at: datetime):
    from advisorai.research.cards import HypothesisCard

    return HypothesisCard(
        artifact_id=_uid("hypothesis"),
        created_at=created_at,
        economic_rationale=(
            "Moskowitz-Ouellette-Pedersen: returns persist 1-12 months "
            "(initial under-reaction); positions scaled inversely to volatility. "
            "Cross-sectional translation: rank by (12-1 month return)/(60d vol)."
        ),
        universe="qlib 105-ticker daily equity universe (HIGH survivorship bias, "
        "carried from #262/#276); dev folds 2016-2022 only",
        horizon="weekly signal, next-open execution, 5-trading-day labels (#276)",
        point_in_time_inputs=("close at signal date and trailing closes only",),
        baseline="mom12_1 (#276): close[t-21]/close[t-252]-1, Top20 equal-weight",
        preregistered_plan=(
            "Score = mom12_1 / trailing-60d-return sample volatility (exact spec in "
            "CANDIDATE_SPEC). Weekly signals 2016-2022, Top20 equal-weight, 5 bps, "
            "identical #276 accounting. Gate unchanged: pooled rank IC >= 0.02 AND "
            "majority of 7 folds beat EW-universe buy-and-hold net. No tuning."
        ),
        failure_modes=(
            "abstract-only claim (PDF paywalled)",
            "survivorship-biased universe (0 delisted)",
            "futures-to-equity adaptation may not transfer",
            "vol scaling may be redundant with mom12_1 ranking",
        ),
        owner="paper-code-demonstrator",
        budget="bounded: <=15 upstream calls, 20-min wall, $0 free model",
        expires_at=datetime(2027, 6, 1, tzinfo=UTC),
        paper_card_ids=(paper_id,),
    )


_BANNED_NAMES = {
    "open",
    "eval",
    "exec",
    "__import__",
    "input",
    "compile",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "breakpoint",
    "help",
}


def validate_candidate_source(raw: str) -> str:
    """AST-only validation (never executes candidate code on the host)."""
    try:
        tree = ast.parse(raw)
    except SyntaxError as exc:
        raise ValueError(f"candidate_not_python:{exc.msg}") from exc
    has_score = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name != "math":
                    raise ValueError(f"candidate_import_forbidden:{alias.name}")
        elif isinstance(node, ast.ImportFrom):
            raise ValueError("candidate_importfrom_forbidden")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.Await)):
            raise ValueError(f"candidate_node_forbidden:{type(node).__name__}")
        elif isinstance(node, ast.Name) and node.id in _BANNED_NAMES:
            raise ValueError(f"candidate_name_forbidden:{node.id}")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise ValueError("candidate_dunder_forbidden")
        elif isinstance(node, ast.FunctionDef) and node.name == "score":
            has_score = True
    if not has_score:
        raise ValueError("candidate_score_missing")
    return raw


def build_hermes_prompt(packet: dict) -> str:
    return (
        "Bounded coding task. Use the write_file tool exactly once to write "
        "/sandbox/candidate.py implementing the specification below exactly. "
        "Use no other tool. Then reply with the single word done.\n"
        f"Specification: {CANDIDATE_SPEC}\n"
        f"Paper packet (context only, do not restate in code): {json.dumps(packet, sort_keys=True)}\n"
    )


def proxy_config() -> str:
    return (
        "model_list:\n"
        f"  - model_name: {PROXY_ALIAS}\n"
        "    litellm_params:\n"
        f"      model: {UPSTREAM_MODEL}\n"
        "      api_key: os.environ/OPENROUTER_API_KEY\n"
        "general_settings:\n"
        "  master_key: os.environ/LITELLM_MASTER_KEY\n"
    )


def hermes_config(base_url: str) -> str:
    return (
        "model:\n"
        f'  default: "{PROXY_ALIAS}"\n'
        '  provider: "custom"\n'
        f'  base_url: "{base_url}"\n'
        '  api_key: "${OPENAI_API_KEY}"\n'
        "agent:\n"
        f"  max_turns: {MAX_TURNS}\n"
        "  api_max_retries: 0\n"
        "delegation:\n"
        "  max_iterations: 2\n"
        "  max_concurrent_children: 1\n"
        "  max_spawn_depth: 1\n"
    )


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _resolve_openrouter_key(secrets_path: Path) -> tuple[str, str]:
    from advisorai.config import CredentialAlias, CredentialResolver, CredentialScope

    resolver = CredentialResolver.from_env_file(secrets_path)
    scoped = resolver.resolve(CredentialScope.LITELLM)
    if scoped.get("OPENROUTER_API_KEY", "").strip():
        return scoped["OPENROUTER_API_KEY"], "OPENROUTER_API_KEY"
    aliased = resolver.resolve(
        CredentialScope.LITELLM,
        aliases=[CredentialAlias(target="OPENROUTER_API_KEY", source="ADVISORAI_LLM_API_KEY")],
    )
    if aliased.get("OPENROUTER_API_KEY", "").strip():
        return aliased["OPENROUTER_API_KEY"], "ADVISORAI_LLM_API_KEY(via alias)"
    raise RuntimeError("credential_missing:OPENROUTER_API_KEY not in LITELLM scope")


def _http_get_json(url: str, api_key: str, timeout: float = 10.0) -> dict:
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {api_key}"}, method="GET"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("proxy_response_not_object")
    return payload


def _bind_ro_once(command: list[str], bound_roots: list[Path], candidate: Path | None) -> None:
    if candidate is None or not candidate.is_dir():
        return
    if any(candidate == r or r in candidate.parents for r in bound_roots):
        return
    command.extend(["--ro-bind", str(candidate), str(candidate)])
    bound_roots.append(candidate)


def _interpreter_prefix_candidates(exe: Path) -> list[Path]:
    """Prefixes to bind so ``exe`` resolves inside bwrap.

    uv-managed venvs symlink bin/python to a CPython tree outside the
    venv, and that tree's own path contains symlink components
    (``cpython-3.13-linux-...`` -> ``cpython-3.13.13-linux-...``), so
    both the lexical symlink target prefix and the fully resolved
    prefix must be bound at their own paths (CI: execvp ENOENT).
    """
    out: list[Path] = []
    cur = exe
    for _ in range(6):
        try:
            if not cur.is_symlink():
                break
            target = Path(os.readlink(cur))
        except OSError:
            break
        if not target.is_absolute():
            target = cur.parent / target
        if len(target.parents) > 1:
            out.append(target.parents[1])
        cur = target
    resolved = exe.resolve()
    if len(resolved.parents) > 1:
        out.append(resolved.parents[1])
    return out


def build_bwrap_command(
    *,
    hermes_venv: Path,
    hermes_clone: Path,
    sandbox_dir: Path,
    child_env: dict[str, str],
    inner_argv: list[str],
    share_net: bool,
) -> list[str]:
    """bwrap argv: foundry posture (cap-drop ALL, clearenv, ro-binds).

    ``share_net=True`` is used ONLY for the Hermes phase (loopback proxy);
    the candidate-evaluation phase passes ``share_net=False`` (no network).
    """
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise RuntimeError("host_sandbox_unavailable:bwrap_not_found")
    command: list[str] = [
        bwrap,
        "--unshare-all",
        *(["--share-net"] if share_net else []),
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/hermes-tmp",
    ]
    bound_roots: list[Path] = []
    for root in (Path("/usr"), Path("/lib"), Path("/lib64"), Path("/etc")):
        if root.is_dir():
            command.extend(["--ro-bind", str(root), str(root)])
            bound_roots.append(root)

    _bind_ro_once(command, bound_roots, hermes_venv)
    _bind_ro_once(command, bound_roots, hermes_venv.resolve())
    _bind_ro_once(command, bound_roots, hermes_clone)
    _bind_ro_once(command, bound_roots, hermes_clone.resolve())
    for _exe_raw in (inner_argv[:1], [hermes_venv / "bin" / "python"]):
        if not _exe_raw:
            continue
        exe = Path(str(_exe_raw[0]))
        if exe.is_absolute():
            for prefix in _interpreter_prefix_candidates(exe):
                _bind_ro_once(command, bound_roots, prefix)
    command.extend(["--bind", str(sandbox_dir), "/sandbox", "--chdir", "/sandbox", "--clearenv"])
    for name, value in child_env.items():
        command.extend(["--setenv", name, value])
    command.extend(["--", *inner_argv])
    return command


def run_hermes_candidate(
    *,
    packet: dict,
    secrets_path: Path,
    hermes_venv: Path,
    litellm_venv: Path,
    hermes_clone: Path,
    work: Path,
    deadline: float,
) -> dict:
    """Bounded real Hermes task via loopback proxy; hard-kills at call cap."""

    result: dict[str, object] = {"status": "not_run"}
    proxy_proc: subprocess.Popen | None = None
    real_values: list[str] = []
    sandbox_dir = work / "hermes-sandbox"
    (sandbox_dir / "hermes-home").mkdir(parents=True, exist_ok=True)
    (sandbox_dir / "tmp").mkdir(parents=True, exist_ok=True)
    try:
        real_key, key_source = _resolve_openrouter_key(secrets_path)
        real_values.append(real_key)
        result["credential_source_name"] = key_source
        synthetic_key = "sk-paper-code-" + _secrets.token_urlsafe(24)
        real_values.append(synthetic_key)
        port = _find_free_port()
        base_url = f"http://127.0.0.1:{port}/v1"
        (sandbox_dir / "packet.json").write_text(json.dumps(packet, indent=2, sort_keys=True))
        (sandbox_dir / "hermes-home" / "config.yaml").write_text(hermes_config(base_url))
        proxy_cfg = work / "litellm-config.yaml"
        proxy_cfg.write_text(proxy_config())
        proxy_log = work / "proxy.log"
        (work / "proxy-home").mkdir(parents=True, exist_ok=True)
        proxy_env = {
            "OPENROUTER_API_KEY": real_key,
            "LITELLM_MASTER_KEY": synthetic_key,
            "HOME": str(work / "proxy-home"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONUNBUFFERED": "1",
        }
        log_fh = proxy_log.open("w", encoding="utf-8")
        proxy_proc = subprocess.Popen(
            [
                str(litellm_venv / "bin" / "litellm"),
                "--config",
                str(proxy_cfg),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            env=proxy_env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            text=True,
        )
        models_ok = False
        ready_deadline = min(time.monotonic() + 90, deadline)
        last_error = ""
        while time.monotonic() < ready_deadline:
            if proxy_proc.poll() is not None:
                last_error = f"proxy_exited:{proxy_proc.returncode}"
                break
            try:
                payload = _http_get_json(f"{base_url}/models", synthetic_key)
                ids = [str(i.get("id")) for i in payload.get("data", []) if isinstance(i, dict)]
                result["proxy_model_ids"] = ids
                models_ok = ids == [PROXY_ALIAS]
                last_error = "" if models_ok else f"proxy_models_mismatch:{ids}"
                if models_ok:
                    break
            except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
                last_error = type(exc).__name__
            time.sleep(1.0)
        if not models_ok:
            raise RuntimeError(f"proxy_not_ready:{last_error}")

        child_env = {
            "HOME": "/sandbox/hermes-home",
            "HERMES_HOME": "/sandbox/hermes-home",
            "TMPDIR": "/sandbox/tmp",
            "PATH": f"{hermes_venv}/bin:/usr/bin:/bin",
            "OPENAI_API_KEY": synthetic_key,
            "OPENAI_BASE_URL": base_url,
            "HERMES_MAX_ITERATIONS": str(MAX_TURNS),
        }
        prompt = build_hermes_prompt(packet)
        hermes_argv = [
            str(hermes_venv / "bin" / "hermes"),
            "-z",
            prompt,
            "--provider",
            "custom",
            "-m",
            PROXY_ALIAS,
            "-t",
            "file",
            "--usage-file",
            "/sandbox/usage.json",
        ]
        sandboxed = build_bwrap_command(
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            sandbox_dir=sandbox_dir,
            child_env=child_env,
            inner_argv=hermes_argv,
            share_net=True,
        )
        result["hermes_bwrap"] = {
            "share_net": "--share-net" in sandboxed,
            "unshare_flags": [a for a in sandboxed if a.startswith("--unshare")],
            "cap_drop_all": "--cap-drop" in sandboxed,
            "clearenv": "--clearenv" in sandboxed,
            "egress_denial_attested": False,
            "egress_note": "loopback proxy needs host net ns; file toolset only (as #294)",
        }
        started = time.monotonic()
        hard_deadline = min(started + HERMES_WALL_SECONDS, deadline)
        timed_out = cap_breached = False
        with subprocess.Popen(
            sandboxed, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        ) as proc:
            while True:
                now = time.monotonic()
                count = (
                    proxy_log.read_text(encoding="utf-8", errors="ignore").count(
                        "/v1/chat/completions"
                    )
                    if proxy_log.is_file()
                    else 0
                )
                result["upstream_calls_observed"] = count
                if count > MAX_UPSTREAM_CALLS:
                    cap_breached = True
                    proc.kill()
                    break
                if now >= hard_deadline:
                    timed_out = True
                    proc.kill()
                    break
                if proc.poll() is not None:
                    break
                time.sleep(1.0)
            try:
                stdout, stderr = proc.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                stdout, stderr = proc.communicate()
        result["hermes_elapsed_seconds"] = round(time.monotonic() - started, 3)
        result["hermes_timed_out"] = timed_out
        result["upstream_cap_breached"] = cap_breached
        result["hermes_exit_code"] = proc.returncode

        def _scrub(text: str) -> str:
            for v in real_values:
                text = text.replace(v, "<redacted>")
            return text[-800:]

        result["hermes_stdout_tail"] = _scrub(stdout or "")
        result["hermes_stderr_tail"] = _scrub(stderr or "")
        usage: dict = {}
        usage_path = sandbox_dir / "usage.json"
        if usage_path.is_file():
            usage = json.loads(usage_path.read_text(encoding="utf-8"))
        result["usage"] = {
            k: usage.get(k)
            for k in (
                "api_calls",
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "estimated_cost_usd",
                "cost_status",
                "model",
                "completed",
                "failed",
            )
        }
        artifact = sandbox_dir / "candidate.py"
        if timed_out:
            raise RuntimeError("hermes_wall_time_budget_exceeded")
        if cap_breached:
            raise RuntimeError("upstream_call_cap_breached")
        if not artifact.is_file():
            raise RuntimeError(f"hermes_artifact_missing:exit={proc.returncode}")
        raw = artifact.read_text(encoding="utf-8")
        result["artifact_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
        result["candidate_source"] = raw
        validate_candidate_source(raw)  # AST only; execution stays in sandbox
        result["status"] = "completed"
    except Exception as exc:
        result["status"] = "failed"
        result["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if proxy_proc is not None and proxy_proc.poll() is None:
            proxy_proc.terminate()
            try:
                proxy_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proxy_proc.kill()
                proxy_proc.wait(timeout=15)
        result["proxy_shutdown"] = True
        blob = json.dumps(result, sort_keys=True, default=str)
        leaked = any(v and v in blob for v in real_values)
        result["secret_values_absent_from_records"] = not leaked
        # retain candidate source for sandbox eval / persistence
        if sandbox_dir.is_dir():
            shutil.copytree(sandbox_dir, work / "hermes-sandbox-retained", dirs_exist_ok=True)
    return result


def run_sandbox_evaluation(
    *,
    candidate_source: str,
    calendar: list[str],
    closes: dict,
    signals: list[str],
    hermes_venv: Path,
    hermes_clone: Path,
    work: Path,
) -> dict:
    """Candidate executes ONLY here: bwrap, no network, timeout-bounded."""
    sandbox_dir = work / "eval-sandbox"
    (sandbox_dir).mkdir(parents=True, exist_ok=True)
    (sandbox_dir / "candidate.py").write_text(candidate_source)
    (sandbox_dir / "eval_runner.py").write_text(_SANDBOX_EVAL_CODE)
    payload = {"calendar": calendar, "closes": closes, "signals": signals}
    (sandbox_dir / "input.json").write_text(json.dumps(payload))
    child_env = {
        "HOME": "/sandbox",
        "TMPDIR": "/sandbox",
        "PATH": f"{hermes_venv}/bin:/usr/bin:/bin",
        "PYTHONUNBUFFERED": "1",
    }
    cmd = build_bwrap_command(
        hermes_venv=hermes_venv,
        hermes_clone=hermes_clone,
        sandbox_dir=sandbox_dir,
        child_env=child_env,
        inner_argv=[str(hermes_venv / "bin" / "python"), "/sandbox/eval_runner.py"],
        share_net=False,
    )
    record: dict[str, object] = {
        "share_net": "--share-net" in cmd,
        "unshare_flags": [a for a in cmd if a.startswith("--unshare")],
        "cap_drop_all": "--cap-drop" in cmd,
        "clearenv": "--clearenv" in cmd,
    }
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=EVAL_WALL_SECONDS)
        record["exit_code"] = done.returncode
        record["stdout_tail"] = (done.stdout or "")[-400:]
        record["stderr_tail"] = (done.stderr or "")[-800:]
        scores_path = sandbox_dir / "scores.json"
        if done.returncode != 0 or not scores_path.is_file():
            raise RuntimeError(
                f"sandbox_eval_failed:exit={done.returncode}"
                f" stderr_tail={(done.stderr or '')[-300:]!r}"
                f" stdout_tail={(done.stdout or '')[-200:]!r}"
            )
        data = json.loads(scores_path.read_text(encoding="utf-8"))
        record["status"] = "completed"
        record["sandbox_failures"] = data.get("failures")
        record["scores"] = data.get("scores", {})
    except subprocess.TimeoutExpired:
        record["status"] = "failed"
        record["failure"] = "sandbox_eval_timeout"
    except Exception as exc:
        record["status"] = "failed"
        record["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    return record


def run_sandbox_evaluation_v2(
    *,
    candidate_source: str,
    frame_payload: dict,
    signals: list[str],
    hermes_venv: Path,
    hermes_clone: Path,
    work: Path,
) -> dict:
    """v2 candidate executes ONLY here: bwrap, no network, timeout-bounded.

    ``frame_payload`` is ``FeatureFrame.to_candidate_payload()`` (tuples
    become JSON lists); the child re-slices it per signal so no row
    beyond the decision idx exists for the candidate, mirroring the
    spawn-subprocess v2 child in ``autoresearch``.
    """
    sandbox_dir = work / "eval-sandbox-v2"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    (sandbox_dir / "candidate.py").write_text(candidate_source)
    (sandbox_dir / "eval_runner.py").write_text(_SANDBOX_EVAL_CODE_V2)
    payload = {"frame": frame_payload, "signals": signals}
    (sandbox_dir / "input.json").write_text(json.dumps(payload))
    child_env = {
        "HOME": "/sandbox",
        "TMPDIR": "/sandbox",
        "PATH": f"{hermes_venv}/bin:/usr/bin:/bin",
        "PYTHONUNBUFFERED": "1",
    }
    cmd = build_bwrap_command(
        hermes_venv=hermes_venv,
        hermes_clone=hermes_clone,
        sandbox_dir=sandbox_dir,
        child_env=child_env,
        inner_argv=[str(hermes_venv / "bin" / "python"), "/sandbox/eval_runner.py"],
        share_net=False,
    )
    record: dict[str, object] = {
        "share_net": "--share-net" in cmd,
        "unshare_flags": [a for a in cmd if a.startswith("--unshare")],
        "cap_drop_all": "--cap-drop" in cmd,
        "clearenv": "--clearenv" in cmd,
        "feature_contract_version": 2,
    }
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=EVAL_WALL_SECONDS)
        record["exit_code"] = done.returncode
        record["stdout_tail"] = (done.stdout or "")[-400:]
        record["stderr_tail"] = (done.stderr or "")[-800:]
        scores_path = sandbox_dir / "scores.json"
        if done.returncode != 0 or not scores_path.is_file():
            raise RuntimeError(
                f"sandbox_eval_failed:exit={done.returncode}"
                f" stderr_tail={(done.stderr or '')[-300:]!r}"
                f" stdout_tail={(done.stdout or '')[-200:]!r}"
            )
        data = json.loads(scores_path.read_text(encoding="utf-8"))
        record["status"] = "completed"
        record["sandbox_failures"] = data.get("failures")
        record["scores"] = data.get("scores", {})
    except subprocess.TimeoutExpired:
        record["status"] = "failed"
        record["failure"] = "sandbox_eval_timeout"
    except Exception as exc:
        record["status"] = "failed"
        record["failure"] = f"{type(exc).__name__}: {exc}"[:500]
    return record


def _load_baselines():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "simple_baselines", ROOT / "scripts" / "run_simple_baselines.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def evaluate_candidate(
    *,
    scores_by_sym: dict,
    provider_root: Path,
    manifest_path: Path,
) -> dict:
    """#276-identical accounting on dev folds 2016-2022; 2023+ truncated away."""
    import numpy as np

    sb = _load_baselines()
    exp = sb.exp
    manifest = exp.verify_provider_manifest(provider_root, manifest_path)
    provider = provider_root / "qlib_provider"
    full_calendar = exp.read_calendar(provider)
    calendar = [d for d in full_calendar if d <= sb.WINDOW_END]  # 2023+ untouched
    cal_idx = {d: i for i, d in enumerate(calendar)}
    instruments = exp.read_instruments(provider)
    if len(instruments) < 100:
        raise ValueError(f"provider has {len(instruments)} instruments (<100): fail closed")
    if "SPY" not in instruments:
        raise ValueError("SPY absent from provider: fail closed")
    opens = {s: exp.read_provider_series(provider, s, "open", calendar) for s in instruments}
    closes = {s: exp.read_provider_series(provider, s, "close", calendar) for s in instruments}
    signals = sb.signal_dates_iso(calendar, sb.TEST_YEARS)
    exec_of = {}
    for sig in signals:
        nxt = cal_idx[sig] + 1
        exec_of[sig] = calendar[nxt] if nxt < len(calendar) else None
    live = [s for s in signals if exec_of[s] is not None]
    intervals = []
    for sig, nxt_sig in zip(live, live[1:], strict=False):
        en = exec_of[nxt_sig]
        if en <= sb.WINDOW_END:
            intervals.append((sig, exec_of[sig], en))
    if not intervals:
        raise ValueError("no intervals in 2016-2022: fail closed")

    def realised(iv):
        _sig, ex, en = iv
        out = {}
        for s in instruments:
            o1, o2 = opens[s].get(ex), opens[s].get(en)
            if o1 and o2 and o1 > 0:
                out[s] = o2 / o1 - 1.0
        return out

    realised_by_sig = {iv[0]: realised(iv) for iv in intervals}
    fold_of_sig = {iv[0]: int(iv[0][:4]) for iv in intervals}

    def score_matrix(score_fn):
        weights, ics_by_fold, all_ics, eligible = {}, {}, [], {}
        for sig, ex, _en in intervals:
            si = cal_idx[sig]
            scores = {}
            for s in instruments:
                if s not in realised_by_sig[sig]:
                    continue
                v = score_fn(s, sig, si)
                if v is not None and math.isfinite(v):
                    scores[s] = v
            ic = exp.spearman_ic(scores, realised_by_sig[sig])
            if ic is not None:
                ics_by_fold.setdefault(fold_of_sig[sig], []).append(ic)
                all_ics.append(ic)
            weights[ex] = exp.topk_weights(scores, k=sb.TOP_K)
            eligible[sig] = len(scores)
        return weights, ics_by_fold, all_ics, eligible

    def _segment_bounds(ivs):
        return cal_idx[ivs[0][1]], cal_idx[ivs[-1][2]]

    def baselines_w(start_date, end_date):
        ew_syms = [s for s in instruments if start_date in opens[s] and end_date in opens[s]]
        ew = sb.buy_and_hold_weights(ew_syms, start_date)
        spy = (
            sb.buy_and_hold_weights(["SPY"], start_date)
            if (start_date in opens["SPY"] and end_date in opens["SPY"])
            else {}
        )
        return ew, spy

    open_mat = {s: sb.ffilled_open_series(opens[s], calendar, cal_idx) for s in instruments}
    folds = sorted({fold_of_sig[iv[0]] for iv in intervals})

    def summarize(name, score_fn):
        weights, ics_by_fold, all_ics, eligible = score_matrix(score_fn)
        ps, pe = _segment_bounds(intervals)
        pooled = sb.run_segment(weights, ps, pe, open_mat, cal_idx)
        ew_w, spy_w = baselines_w(calendar[ps], calendar[pe])
        pooled_ew = sb.run_segment(ew_w, ps, pe, open_mat, cal_idx)
        pooled_spy = sb.run_segment(spy_w, ps, pe, open_mat, cal_idx)
        wins, fold_rows = 0, {}
        for year in folds:
            fivs = [iv for iv in intervals if fold_of_sig[iv[0]] == year]
            fs, fe = _segment_bounds(fivs)
            fw = {ex: weights[ex] for _s, ex, _e in fivs}
            fm = sb.run_segment(fw, fs, fe, open_mat, cal_idx)
            few_w, fspy_w = baselines_w(calendar[fs], calendar[fe])
            few = sb.run_segment(few_w, fs, fe, open_mat, cal_idx)
            fspy = sb.run_segment(fspy_w, fs, fe, open_mat, cal_idx)
            beat = bool(fm["comp_net_pct"] > few["comp_net_pct"])
            wins += int(beat)
            fics = ics_by_fold.get(year, [])
            fold_rows[str(year)] = {
                "mean_ic": float(np.mean(fics)) if fics else None,
                "comp_net_pct": float(fm["comp_net_pct"]),
                "ew_universe_net_pct": float(few["comp_net_pct"]),
                "spy_net_pct": float(fspy["comp_net_pct"]),
                "beat_ew": beat,
            }
        mean_ic = float(np.mean(all_ics)) if all_ics else None
        icir = (
            float(np.mean(all_ics) / np.std(all_ics, ddof=1))
            if len(all_ics) > 1 and np.std(all_ics, ddof=1) > 0
            else None
        )
        return {
            "pooled": {
                **pooled,
                "mean_ic": mean_ic,
                "icir": icir,
                "n_ic_signals": len(all_ics),
                "mean_eligible": float(np.mean(list(eligible.values()))) if eligible else None,
            },
            "pooled_ew_universe_buy_and_hold": pooled_ew,
            "pooled_spy_buy_and_hold": pooled_spy,
            "folds": fold_rows,
            "fold_wins_vs_ew": wins,
            "n_folds": len(folds),
            "gate_pass": sb.gate_verdict(mean_ic, wins, len(folds)),
        }

    candidate = summarize(
        "candidate",
        lambda s, sig, _si: scores_by_sym.get(s, {}).get(sig),
    )
    mom = summarize("mom12_1", lambda s, sig, si: sb.mom12_1_score(closes[s], calendar, si))
    return {
        "manifest_verified_files": len(manifest["provider_files"]),
        "instruments": len(instruments),
        "calendar_dev": [calendar[0], calendar[-1], len(calendar)],
        "calendar_full_excluded_after": sb.WINDOW_END,
        "n_intervals": len(intervals),
        "span": [intervals[0][1], intervals[-1][2]],
        "candidate": candidate,
        "baseline_mom12_1": mom,
        "cost_bps_per_unit": sb.COST_BPS,
        "top_k": sb.TOP_K,
    }


def _persist_outcome(
    *,
    registry_path: Path,
    paper_card,
    hypothesis_card,
    candidate_source: str | None,
    candidate_sha: str | None,
    failure: str | None,
    evaluation: dict | None,
    hermes_record: dict,
    sandbox_record: dict | None,
    created_at: datetime,
) -> dict:
    from advisorai.research.cards import (
        ArtifactStatus,
        CandidateFactorArtifact,
        ExperimentArtifact,
        ValidationReport,
    )
    from advisorai.research.registry import ResearchRegistry

    registry = ResearchRegistry(registry_path)
    paper = registry.store(paper_card, record_type="paper")
    hypothesis = registry.store(hypothesis_card, record_type="hypothesis")
    registry.link(paper.artifact_id, hypothesis.artifact_id, "paper_supports_hypothesis")

    approved = bool(evaluation and evaluation["candidate"]["gate_pass"])
    cand = evaluation["candidate"] if evaluation else None
    pooled = cand["pooled"] if cand else {}
    source_for_hash = candidate_source or f"hermes_failed:{failure}"
    factor_id = _uid("factor:candidate")
    factor = registry.store(
        CandidateFactorArtifact(
            artifact_id=factor_id,
            created_at=created_at,
            dsl_ast_hash=hashlib.sha256(source_for_hash.encode()).hexdigest(),
            dsl_source=candidate_source or f"# hermes candidate unavailable: {failure}\n",
            lineage=(
                f"source:openalex:{OPENALEX_WORK_ID}",
                f"doi:{PAPER_DOI}",
                f"hypothesis:{hypothesis.artifact_id}",
                f"hermes_artifact_sha256:{candidate_sha}",
            ),
            feature_versions=("paper-code-candidate-v1",),
            lookbacks=(252, 60),
            universe="qlib105-dev2016-2022",
            hypothesis_card_id=hypothesis.artifact_id,
            status=ArtifactStatus.VALIDATED if approved else ArtifactStatus.REJECTED,
        ),
        record_type="factor",
    )
    registry.link(hypothesis.artifact_id, factor.artifact_id, "hypothesis_proposes_factor")

    mom_pooled = {}
    if evaluation:
        mom_pooled = evaluation["baseline_mom12_1"]["pooled"]
    metrics = {
        "outcome": "accepted" if approved else "rejected",
        "candidate_mean_ic": str(pooled.get("mean_ic")),
        "candidate_comp_net_pct": str(pooled.get("comp_net_pct")),
        "candidate_icir": str(pooled.get("icir")),
        "candidate_fold_wins_vs_ew": str(cand["fold_wins_vs_ew"]) if cand else "0",
        "ew_pooled_net_pct": str(cand["pooled_ew_universe_buy_and_hold"].get("comp_net_pct"))
        if cand
        else "n/a",
        "mom12_1_mean_ic": str(mom_pooled.get("mean_ic")),
        "mom12_1_comp_net_pct": str(mom_pooled.get("comp_net_pct")),
        "mom12_1_fold_wins_vs_ew": str(evaluation["baseline_mom12_1"]["fold_wins_vs_ew"])
        if evaluation
        else "n/a",
        "gate": "pooled_ic>=0.02 AND majority folds beat EW (#276 unchanged)",
        "upstream_calls": str(
            hermes_record.get(
                "upstream_calls_observed", (hermes_record.get("usage") or {}).get("api_calls")
            )
        ),
        "hermes_artifact_sha256": str(candidate_sha),
        "sandbox_eval_status": str((sandbox_record or {}).get("status")),
        "failure": str(failure),
        "data_window": "dev folds 2016-2022 only; 2023+ truncated away",
        "trading_authority": "none",
    }
    env_hash = hashlib.sha256(f"{sys.version}|{UPSTREAM_MODEL}|paper-code-v1".encode()).hexdigest()
    data_hash = hashlib.sha256(
        json.dumps((evaluation or {}).get("calendar_dev"), sort_keys=True).encode()
    ).hexdigest()
    exp_id = _uid("experiment:candidate")
    experiment = registry.store(
        ExperimentArtifact(
            artifact_id=exp_id,
            created_at=created_at,
            candidate_id=factor.artifact_id,
            code_hash=hashlib.sha256(source_for_hash.encode()).hexdigest(),
            data_snapshot_hash=data_hash,
            environment_hash=env_hash,
            windows=tuple(
                f"dev-{y}" for y in (evaluation or {}).get("candidate", {}).get("folds", {}).keys()
            )
            or ("dev-2016-2022",),
            metrics=metrics,
            trial_count=1,
            status=ArtifactStatus.VALIDATED if approved else ArtifactStatus.REJECTED,
        ),
        record_type="experiment",
    )
    registry.link(factor.artifact_id, experiment.artifact_id, "factor_tested_by_experiment")

    rationale = (
        "approved: preregistered #276 gate passed on dev folds 2016-2022"
        if approved
        else f"rejected: preregistered #276 gate not passed (failure={failure})"
    )
    val_id = _uid("validation:candidate")
    validation = registry.store(
        ValidationReport(
            artifact_id=val_id,
            created_at=created_at,
            experiment_id=experiment.artifact_id,
            leakage_check="candidate AST-validated pure function; executed only in "
            "no-network bwrap; scores use trailing closes only",
            temporal_validation="weekly signals 2016-2022, next-open execution, "
            "5-day labels; 2023+ truncated before reads",
            multiple_testing="one preregistered candidate, one trial, no tuning",
            independent_replay=f"hermes artifact sha256={candidate_sha}; sandbox "
            f"status={(sandbox_record or {}).get('status')}",
            stability="deterministic closes/vol formula; gate evaluated once",
            portfolio_incrementality="compared vs EW buy-and-hold, SPY, and mom12_1 "
            "under identical #276 accounting",
            approved=approved,
            rationale=rationale,
        ),
        record_type="validation",
    )
    registry.link(experiment.artifact_id, validation.artifact_id, "experiment_validated_by")
    # retrieval proof
    proof = {}
    for label, rec in (
        ("paper", paper),
        ("hypothesis", hypothesis),
        ("factor", factor),
        ("experiment", experiment),
        ("validation", validation),
    ):
        got = registry.get(rec.artifact_id)
        proof[label] = str(got.artifact_id) == str(rec.artifact_id)
    return {
        "approved": approved,
        "ids": {
            "paper": str(paper.artifact_id),
            "hypothesis": str(hypothesis.artifact_id),
            "factor": str(factor.artifact_id),
            "experiment": str(experiment.artifact_id),
            "validation": str(validation.artifact_id),
        },
        "retrieval_proof": proof,
        "registry_counts": {
            t: registry.count(t)
            for t in ("paper", "hypothesis", "factor", "experiment", "validation")
        },
    }


def run_demonstrator(
    *,
    secrets_path: Path,
    hermes_venv: Path,
    litellm_venv: Path,
    hermes_clone: Path,
    provider_root: Path,
    manifest_path: Path,
    workdir: Path,
    registry_path: Path,
    evidence_out: Path | None,
) -> dict:
    import tempfile

    started = time.monotonic()
    deadline = started + WALL_SECONDS
    evidence: dict[str, object] = {
        "schema": SCHEMA,
        "started_at": _now().isoformat(),
        "status": "not_run",
        "bounds": {
            "max_upstream_calls": MAX_UPSTREAM_CALLS,
            "max_turns": MAX_TURNS,
            "hermes_wall_seconds": HERMES_WALL_SECONDS,
            "overall_wall_seconds": WALL_SECONDS,
            "api_max_retries": 0,
        },
        "labels": {
            "paper": "REAL (OpenAlex API fetch, no key; PDF attempted once)",
            "model": "REAL (upstream Hermes via loopback LiteLLM proxy, free alias)",
            "data": "REAL dev folds 2016-2022 (2023+ CONSUMED, truncated away)",
            "candidate_code": "REAL Hermes artifact, executed only in no-network bwrap",
        },
    }
    workdir.mkdir(parents=True, exist_ok=True)
    created_at = _now()
    failure: str | None = None
    evaluation: dict | None = None
    sandbox_record: dict | None = None
    hermes_record: dict = {}
    candidate_source: str | None = None
    candidate_sha: str | None = None
    paper_card = hypothesis_card = None
    try:
        fetched = fetch_paper()
        evidence["paper_fetch"] = fetched
        paper_card = build_paper_card(fetched, created_at=created_at)
        hypothesis_card = build_hypothesis_card(paper_card.artifact_id, created_at=created_at)
        # Persist paper+hypothesis first: survives any later failure.
        from advisorai.research.registry import ResearchRegistry

        _reg = ResearchRegistry(registry_path)
        _reg.store(paper_card, record_type="paper")
        _reg.store(hypothesis_card, record_type="hypothesis")
        _reg.link(paper_card.artifact_id, hypothesis_card.artifact_id, "paper_supports_hypothesis")
        evidence["preregistered_before_hermes_and_eval"] = True

        packet = {
            "source_id": f"openalex:{OPENALEX_WORK_ID}",
            "doi": PAPER_DOI,
            "title": fetched["title"],
            "authors": fetched["authors"],
            "abstract": fetched["abstract"],
            "specification": CANDIDATE_SPEC,
        }
        work = Path(tempfile.mkdtemp(prefix="paper-code-", dir=str(workdir)))
        hermes_record = run_hermes_candidate(
            packet=packet,
            secrets_path=secrets_path,
            hermes_venv=hermes_venv,
            litellm_venv=litellm_venv,
            hermes_clone=hermes_clone,
            work=work,
            deadline=deadline,
        )
        evidence["hermes"] = {k: v for k, v in hermes_record.items() if k != "candidate_source"}
        if hermes_record.get("status") != "completed":
            raise RuntimeError(f"hermes_failed:{hermes_record.get('failure')}")
        candidate_source = str(hermes_record["candidate_source"])
        candidate_sha = str(hermes_record["artifact_sha256"])

        # Prepare dev-only closes/signals first (host reads data; candidate
        # functions are only ever executed inside the sandbox below).
        sb = _load_baselines()
        exp = sb.exp
        exp.verify_provider_manifest(provider_root, manifest_path)
        provider = provider_root / "qlib_provider"
        full_calendar = exp.read_calendar(provider)
        calendar = [d for d in full_calendar if d <= sb.WINDOW_END]
        instruments = exp.read_instruments(provider)
        closes_all = {
            s: exp.read_provider_series(provider, s, "close", calendar) for s in instruments
        }
        signals = sb.signal_dates_iso(calendar, sb.TEST_YEARS)
        closes_sparse = {
            s: {d: v for d, v in series.items() if v is not None}
            for s, series in closes_all.items()
        }
        sandbox_record = run_sandbox_evaluation(
            candidate_source=candidate_source,
            calendar=calendar,
            closes=closes_sparse,
            signals=signals,
            hermes_venv=hermes_venv,
            hermes_clone=hermes_clone,
            work=work,
        )
        evidence["sandbox_evaluation"] = {
            k: v for k, v in (sandbox_record or {}).items() if k != "scores"
        }
        if not sandbox_record or sandbox_record.get("status") != "completed":
            raise RuntimeError(f"sandbox_eval_failed:{(sandbox_record or {}).get('failure')}")
        scores = sandbox_record["scores"]
        if not any(scores.values()):
            raise RuntimeError("candidate_produced_no_finite_scores")
        evaluation = evaluate_candidate(
            scores_by_sym=scores, provider_root=provider_root, manifest_path=manifest_path
        )
        evidence["evaluation"] = evaluation
        evidence["status"] = "completed"
    except Exception as exc:
        failure = f"{type(exc).__name__}: {exc}"[:500]
        evidence["failure"] = failure
        evidence["status"] = "failed_workflow"
    finally:
        # Persist outcome either way (if paper fetch itself failed, record that).
        if paper_card is not None and hypothesis_card is not None:
            try:
                persistence = _persist_outcome(
                    registry_path=registry_path,
                    paper_card=paper_card,
                    hypothesis_card=hypothesis_card,
                    candidate_source=candidate_source,
                    candidate_sha=candidate_sha,
                    failure=failure,
                    evaluation=evaluation,
                    hermes_record=hermes_record,
                    sandbox_record=sandbox_record,
                    created_at=created_at,
                )
                evidence["persistence"] = persistence
                evidence["outcome"] = "accepted" if persistence["approved"] else "rejected"
            except Exception as exc:  # persistence failure is itself evidence
                evidence["persistence_failure"] = f"{type(exc).__name__}: {exc}"[:500]
                evidence["outcome"] = "rejected"
        else:
            evidence["outcome"] = "rejected"
            evidence["persistence_failure"] = "paper_fetch_failed_before_cards"
        evidence["elapsed_seconds"] = round(time.monotonic() - started, 3)
        evidence["finished_at"] = _now().isoformat()
        if evidence_out is not None:
            evidence_out.parent.mkdir(parents=True, exist_ok=True)
            evidence_out.write_text(
                json.dumps(evidence, indent=2, sort_keys=True, default=float) + "\n"
            )
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secrets-path", type=Path, default=Path("/mnt/c/projects/advisorai-v3/secrets.env")
    )
    parser.add_argument("--hermes-venv", type=Path, default=Path("/tmp/hermes-smoke-venv"))
    parser.add_argument("--litellm-venv", type=Path, default=Path("/tmp/litellm-proxy-venv"))
    parser.add_argument(
        "--hermes-clone", type=Path, default=Path.home() / "advisorai-external" / "hermes-agent"
    )
    parser.add_argument(
        "--provider-root", type=Path, default=Path("/tmp/omp-baselines/artifacts/qlib-universe")
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "docs/evidence/qlib-universe-manifest-rebuilt-2026-12-11.json",
    )
    parser.add_argument("--workdir", type=Path, default=Path("/tmp/paper-code-work"))
    parser.add_argument(
        "--registry-path", type=Path, default=Path("/tmp/paper-code-work/research.sqlite3")
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/evidence/paper-code-demonstrator-2026-12-11.json",
    )
    args = parser.parse_args()
    if os.environ.get("ADVISORAI_RUN_PAPER_CODE") != "1":
        print("refused: set ADVISORAI_RUN_PAPER_CODE=1 to run the demonstrator")
        return 2
    for name, path in (
        ("hermes_venv", args.hermes_venv),
        ("litellm_venv", args.litellm_venv),
        ("hermes_clone", args.hermes_clone),
        ("provider_root", args.provider_root),
    ):
        if not path.is_dir():
            print(f"refused: {name} missing: {path}")
            return 2
    evidence = run_demonstrator(
        secrets_path=args.secrets_path,
        hermes_venv=args.hermes_venv,
        litellm_venv=args.litellm_venv,
        hermes_clone=args.hermes_clone,
        provider_root=args.provider_root,
        manifest_path=args.manifest,
        workdir=args.workdir,
        registry_path=args.registry_path,
        evidence_out=args.evidence_out,
    )
    summary = {k: evidence.get(k) for k in ("status", "outcome", "failure", "elapsed_seconds")}
    if isinstance(evidence.get("persistence"), dict):
        summary["persistence"] = evidence["persistence"]
    print(json.dumps(summary, sort_keys=True, default=str))
    return 0 if evidence.get("persistence") else 1


if __name__ == "__main__":
    raise SystemExit(main())
