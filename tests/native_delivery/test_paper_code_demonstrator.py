"""Paper->code demonstrator: skip-guarded unit tests (no network/model).

Covers the consumer-visible safety contracts: candidate AST validation
(host never executes candidate code), exact-spec prompt, abstract
reconstruction, and the no-network sandbox command shape. The real run
is gated behind ADVISORAI_RUN_PAPER_CODE=1 and is not exercised here.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "paper_code_demonstrator", ROOT / "scripts" / "run_paper_code_demonstrator.py"
)
pcd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pcd)

_GOOD = (
    "import math\n\n"
    "def score(series, calendar, idx):\n"
    "    return None\n"
)


def test_validate_candidate_accepts_pure_math_score():
    assert pcd.validate_candidate_source(_GOOD) == _GOOD


@pytest.mark.parametrize(
    "bad",
    [
        "import os\ndef score(s, c, i):\n    return None\n",
        "from os import path\ndef score(s, c, i):\n    return None\n",
        "def score(s, c, i):\n    return open('/etc/passwd').read()\n",
        "def score(s, c, i):\n    return eval('1')\n",
        "def score(s, c, i):\n    return s.__class__\n",
        "x = 1\n",
        "def score(:\n",
    ],
)
def test_validate_candidate_rejects_unsafe_or_missing(bad):
    with pytest.raises(ValueError):
        pcd.validate_candidate_source(bad)


def test_reconstruct_abstract_orders_words():
    work = {"abstract_inverted_index": {"world": [1], "hello": [0], "again": [2]}}
    assert pcd.reconstruct_abstract(work) == "hello world again"
    assert pcd.reconstruct_abstract({}) == ""


def test_prompt_embeds_exact_spec_and_single_write():
    prompt = pcd.build_hermes_prompt({"title": "t"})
    assert pcd.CANDIDATE_SPEC in prompt
    assert "mom / vol" in prompt
    assert "write_file tool exactly once" in prompt
    assert "/sandbox/candidate.py" in prompt


def test_proxy_config_has_only_free_alias_and_env_refs():
    cfg = pcd.proxy_config()
    assert pcd.UPSTREAM_MODEL in cfg
    assert "os.environ/OPENROUTER_API_KEY" in cfg
    assert cfg.count("model_name:") == 1


def test_bwrap_eval_variant_has_no_shared_net():
    cmd = pcd.build_bwrap_command(
        hermes_venv=Path("/tmp/hermes-smoke-venv"),
        hermes_clone=Path.home() / "advisorai-external" / "hermes-agent",
        sandbox_dir=Path("/tmp/sandbox"),
        child_env={},
        inner_argv=["/bin/true"],
        share_net=False,
    )
    assert "--share-net" not in cmd
    assert "--clearenv" in cmd and "--cap-drop" in cmd
    cmd_shared = pcd.build_bwrap_command(
        hermes_venv=Path("/tmp/hermes-smoke-venv"),
        hermes_clone=Path.home() / "advisorai-external" / "hermes-agent",
        sandbox_dir=Path("/tmp/sandbox"),
        child_env={},
        inner_argv=["/bin/true"],
        share_net=True,
    )
    assert "--share-net" in cmd_shared

def test_bounds_are_preregistered_constants():
    assert pcd.MAX_UPSTREAM_CALLS == 15
    assert pcd.MAX_TURNS == 4
    assert pcd.WALL_SECONDS == 1200
    assert pcd.PAPER_DOI == "10.1016/j.jfineco.2011.11.003"


def test_paper_card_builder_is_citation_only():
    pytest.importorskip("pydantic")
    from datetime import UTC, datetime

    fetched = {
        "raw_sha256": "a" * 64,
        "raw_size_bytes": 123,
        "observed_at": "2026-12-11T00:00:00+00:00",
        "doi": "10.1016/j.jfineco.2011.11.003",
        "title": "Time series momentum",
        "publication_year": 2012,
        "authors": ["Tobias J. Moskowitz"],
        "abstract": "We document persistence. More detail here.",
        "pdf_attempt": {"is_pdf": False},
    }
    card = pcd.build_paper_card(fetched, created_at=datetime(2026, 12, 11, tzinfo=UTC))
    assert card.requested_use.value == "citation_only"
    assert card.source_doi == "10.1016/j.jfineco.2011.11.003"
    assert card.claimed_result.startswith("We document persistence")
    assert any("abstract-only" in x for x in card.limitations)
