"""I6 Research Brain: one bounded end-to-end cycle on existing interfaces.

Source intake uses the existing ``ResearchMetadataScout`` with an injected
transport returning a labeled OpenAlex-shaped fixture body (no network in
CI; citation-only per source policy, abstract body never stored). Replay is
the existing Factor DSL evaluator over a labeled synthetic PIT fixture,
scored against the preregistered momentum baseline; the shared momentum
exposure replay in ``research.replay`` needs a qualified multi-year market
snapshot and is not exercised here. Records land in the existing
``ResearchRegistry`` (no second store) and are retrieved through the
existing FTS ``ResearchRetrieval``. Research outputs carry no trading
authority. The native Hermes pipeline is NOT demonstrated here.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

import pytest

from advisorai.integrations import HttpClientConfig, SafeHttpClient
from advisorai.ledger import SqliteLedgers
from advisorai.research import (
    ArtifactStatus,
    CandidateFactorArtifact,
    ExperimentArtifact,
    HypothesisCard,
    JobState,
    PaperCard,
    PromotionDecision,
    ResearchCoordinator,
    ResearchMetadataProvider,
    ResearchMetadataScout,
    ResearchRegistry,
    ResearchRetrieval,
    ResearchRole,
    ResearchSourceUse,
    ValidationReport,
)
from advisorai.research import factors as dsl

FIXED_TIME = datetime(2026, 12, 10, tzinfo=UTC)
NS = "i6-research-brain-v1"
TOKEN = "meanreversioni6"

_OPENALEX_BODY = json.dumps(
    {
        "title": "Short-horizon mean reversion after liquidity shocks",
        "publication_date": "2024-02-03",
        "authorships": [{"author": {"display_name": "Fixture Author"}}],
        "open_access": {"license": "cc-by"},
        "best_oa_location": {
            "landing_page_url": "https://example.org/work",
            "version": "publishedVersion",
            "license": "CC-BY-4.0",
        },
        "abstract_inverted_index": {"secret abstract body must not be stored": [0]},
    }
).encode()

# Labeled synthetic PIT fixture (NOT market data): alternating bar deltas.
_CLOSES = (100, 102, 101, 103, 102, 104, 103, 105, 104, 106)
_SERIES = {
    "close": tuple(Decimal(v) for v in _CLOSES),
    "open": tuple(Decimal(v) for v in (100, 100, 102, 101, 103, 102, 104, 103, 105, 104)),
}
_SNAPSHOT_HASH = hashlib.sha256(
    json.dumps(
        {k: [str(v) for v in vals] for k, vals in _SERIES.items()}, sort_keys=True
    ).encode()
).hexdigest()
_CODE_HASH = hashlib.sha256(Path(dsl.__file__ or "").read_bytes()).hexdigest()
_ENV_HASH = hashlib.sha256(b"i6-bounded-cycle-env-v1").hexdigest()

_ACCEPTED_DSL = '{"op": "neg", "args": [{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}]}'
_REJECTED_DSL = '{"op": "ts_delta", "args": [{"field": "close"}, {"field": "open"}]}'


def _uid(kind: str) -> UUID:
    return uuid5(__import__("uuid").NAMESPACE_URL, f"{NS}:{kind}")


def _scout_with_fixture_transport(tmp_path: Path):
    ledgers = SqliteLedgers(tmp_path / "jobs.sqlite3")
    coordinator = ResearchCoordinator(ledgers, max_workers=1)
    registry = ResearchRegistry(tmp_path / "research.sqlite3")
    calls: list[str] = []

    def requester(method, url, headers, body, timeout):  # noqa: ANN001 - fake transport
        calls.append(url)
        return 200, _OPENALEX_BODY, (("Content-Type", "application/json"),)

    client = SafeHttpClient(
        HttpClientConfig(
            allowed_hosts=("api.openalex.org",),
            max_retries=0,
            max_response_bytes=512 * 1024,
            requests_per_second=100,
            user_agent="advisorai-v3/research-metadata-scout",
        ),
        requester=requester,
        sleeper=lambda _delay: None,
    )
    scout = ResearchMetadataScout(
        registry=registry,
        coordinator=coordinator,
        clients={ResearchMetadataProvider.OPENALEX_API: client},
    )
    return scout, registry, coordinator, calls


def _hit_rate(source: str) -> tuple[str, int, int]:
    values = dsl.evaluate(dsl.parse(source), _SERIES).values
    correct = total = 0
    for i in range(len(values) - 1):
        nxt = _SERIES["close"][i + 1] - _SERIES["open"][i + 1]
        if values[i] == 0 or nxt == 0:
            continue
        total += 1
        correct += int((values[i] > 0) == (nxt > 0))
    return (f"{correct / total:.4f}" if total else "0.0000"), correct, total


def _store_cycle(registry: ResearchRegistry, paper_id: UUID) -> dict[str, UUID]:
    """Store hypothesis -> two factors -> experiments -> validations (+promotion).

    Deterministic ids + fixed timestamps make a rerun store-identical,
    which is what makes the cycle idempotent/restart-resumable.
    """
    baseline_rate, _, _ = _hit_rate(_REJECTED_DSL)  # preregistered baseline: momentum
    hyp_id = _uid("hypothesis")
    registry.store(
        HypothesisCard(
            artifact_id=hyp_id,
            created_at=FIXED_TIME,
            economic_rationale=f"{TOKEN}: liquidity shocks overshoot then revert",
            universe="SYNTHETIC-FIXTURE",
            horizon="1bar",
            point_in_time_inputs=("close", "open"),
            baseline="momentum ts_delta(close,open)",
            preregistered_plan="score sign vs next-bar delta on labeled synthetic fixture",
            failure_modes=("fixture is not market data",),
            owner="i6-bounded-cycle",
            expires_at=datetime(2027, 6, 1, tzinfo=UTC),
            paper_card_ids=(paper_id,),
        ),
        record_type="hypothesis",
    )
    registry.link(paper_id, hyp_id, "paper_supports_hypothesis")
    ids: dict[str, UUID] = {"hypothesis": hyp_id}
    validations: dict[str, ValidationReport] = {}
    for label, source in (("accepted", _ACCEPTED_DSL), ("rejected", _REJECTED_DSL)):
        expr = dsl.parse(source)
        factor_id = _uid(f"factor:{label}")
        registry.store(
            CandidateFactorArtifact(
                artifact_id=factor_id,
                created_at=FIXED_TIME,
                dsl_ast_hash=dsl.canonical_hash(expr),
                dsl_source=source,
                lineage=(f"source:openalex-citation-only:{TOKEN}", f"hypothesis:{hyp_id}"),
                feature_versions=("synthetic-fixture-i6-v1",),
                lookbacks=(1,),
                universe="SYNTHETIC-FIXTURE",
                hypothesis_card_id=hyp_id,
                status=ArtifactStatus.PROPOSED,
            ),
            record_type="factor",
        )
        registry.link(hyp_id, factor_id, "hypothesis_proposes_factor")
        rate, correct, total = _hit_rate(source)
        approved = float(rate) > float(baseline_rate) and float(rate) >= 0.6
        exp_id = _uid(f"experiment:{label}")
        registry.store(
            ExperimentArtifact(
                artifact_id=exp_id,
                created_at=FIXED_TIME,
                candidate_id=factor_id,
                code_hash=_CODE_HASH,
                data_snapshot_hash=_SNAPSHOT_HASH,
                environment_hash=_ENV_HASH,
                windows=("synthetic-fixture-all-bars",),
                metrics={
                    "candidate_hit_rate": rate,
                    "baseline_hit_rate": baseline_rate,
                    "correct": str(correct),
                    "predictions": str(total),
                    "snapshot_source": "synthetic-fixture-labeled-not-market-data",
                    "trading_authority": "none",
                    "cycle_token": TOKEN,
                },
                trial_count=1,
                status=ArtifactStatus.VALIDATED if approved else ArtifactStatus.REJECTED,
            ),
            record_type="experiment",
        )
        registry.link(factor_id, exp_id, "factor_tested_by_experiment")
        val_id = _uid(f"validation:{label}")
        validation = registry.store(
            ValidationReport(
                artifact_id=val_id,
                created_at=FIXED_TIME,
                experiment_id=exp_id,
                leakage_check="DSL evaluator is past-only by construction",
                temporal_validation="sign scored vs next bar only",
                multiple_testing="two preregistered candidates, both retained",
                independent_replay=f"factors.evaluate recomputed hit_rate={rate} vs baseline {baseline_rate}",
                stability="deterministic on frozen synthetic fixture",
                portfolio_incrementality="not assessed; no trading authority",
                approved=approved,
                rationale=f"{TOKEN} {'approved: beats baseline' if approved else 'rejected: does not beat baseline'}",
            ),
            record_type="validation",
        )
        registry.link(exp_id, val_id, "experiment_validated_by")
        ids[label] = factor_id
        ids[f"{label}_experiment"] = exp_id
        ids[f"{label}_validation"] = val_id
        validations[label] = validation
    if validations["accepted"].approved:
        promo_id = _uid("promotion:accepted")
        registry.store(
            PromotionDecision(
                artifact_id=promo_id,
                created_at=FIXED_TIME,
                experiment_id=ids["accepted_experiment"],
                validation_id=ids["accepted_validation"],
                policy_version="i6-bounded-cycle-v1",
                scope="research_candidate_only_no_trading_authority",
                expiry=datetime(2027, 6, 1, tzinfo=UTC),
                rollback_condition="fixture evidence superseded by qualified snapshot replay",
                approver="i6-bounded-cycle",
                approved=True,
            ),
            record_type="promotion",
        )
        registry.link(ids["accepted_validation"], promo_id, "validation_decided_by")
        ids["promotion"] = promo_id
    return ids


def test_i6_bounded_cycle_accept_and_reject_retrievable(tmp_path):
    scout, registry, _coordinator, calls = _scout_with_fixture_transport(tmp_path)
    run = scout.execute(
        PaperCard(
            source_url="https://openalex.org/W2741809807",
            claimed_result="researcher supplied source claim",
            relevance="factor research",
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
    )
    assert run.paper is not None and calls
    paper = run.paper
    assert paper.permitted_use is ResearchSourceUse.CITATION_ONLY
    assert paper.source_family is not None and paper.source_metadata_sha256
    assert "secret abstract" not in paper.model_dump_json()

    ids = _store_cycle(registry, paper.artifact_id)
    accepted = registry.get(ids["accepted_validation"])
    rejected = registry.get(ids["rejected_validation"])
    assert accepted.approved is True and rejected.approved is False
    assert registry.get(ids["promotion"]).approved is True
    assert "no_trading_authority" in registry.get(ids["promotion"]).scope
    chain_types = {kind for kind, _ in registry.chain(ids["promotion"])}
    assert {"paper", "hypothesis", "factor", "experiment", "validation", "promotion"} <= chain_types

    retrieval = ResearchRetrieval(registry.database_path)
    assert retrieval.rebuild() >= 6
    hits = retrieval.search(TOKEN)
    hit_ids = {hit.artifact_id for hit in hits}
    assert ids["accepted_validation"] in hit_ids
    assert ids["rejected_validation"] in hit_ids
    assert ids["hypothesis"] in hit_ids


_FRESH_PROCESS_READER = """
import json
import sys
from pathlib import Path
from uuid import UUID

from advisorai.research import ResearchRegistry, ResearchRetrieval

db, accepted, rejected, promotion, paper, token = sys.argv[1:7]
registry = ResearchRegistry(Path(db))


def approved(artifact_id):
    artifact = registry.get(UUID(artifact_id))
    return bool(artifact.approved) if artifact is not None else None


paper_card = registry.get(UUID(paper))
retrieval = ResearchRetrieval(Path(db))
retrieval.rebuild()
print(
    json.dumps(
        {
            "counts": {
                kind: registry.count(kind)
                for kind in ("paper", "hypothesis", "factor", "experiment", "validation", "promotion")
            },
            "accepted_approved": approved(accepted),
            "rejected_approved": approved(rejected),
            "promotion_approved": approved(promotion),
            "chain_kinds": sorted({kind for kind, _ in registry.chain(UUID(promotion))}),
            "chain_ids": sorted(str(i) for _, i in registry.chain(UUID(promotion))),
            "paper_source_url": paper_card.source_url if paper_card is not None else None,
            "hits": sorted(str(hit.artifact_id) for hit in retrieval.search(token)),
        }
    )
)
"""


def test_i6_memory_survives_fresh_process_restart(tmp_path):
    """Restart survival across a REAL process boundary: the cycle is stored
    by this process, then a fresh interpreter reopens the same registry
    database and must see good AND bad outcomes with their source chain."""
    scout, registry, _coordinator, _calls = _scout_with_fixture_transport(tmp_path)
    paper = scout.execute(
        PaperCard(
            source_url="https://openalex.org/W2741809807",
            claimed_result="researcher supplied source claim",
            relevance="factor research",
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
    ).paper
    assert paper is not None
    ids = _store_cycle(registry, paper.artifact_id)
    parent_counts = {
        t: registry.count(t)
        for t in ("paper", "hypothesis", "factor", "experiment", "validation", "promotion")
    }

    repo_root = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src") + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            _FRESH_PROCESS_READER,
            str(registry.database_path),
            str(ids["accepted_validation"]),
            str(ids["rejected_validation"]),
            str(ids["promotion"]),
            str(paper.artifact_id),
            TOKEN,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])

    assert data["counts"] == parent_counts
    assert data["accepted_approved"] is True  # good outcome survives
    assert data["rejected_approved"] is False  # bad outcome survives, not dropped
    assert data["promotion_approved"] is True
    assert {"paper", "hypothesis", "factor", "experiment", "validation", "promotion"} <= set(
        data["chain_kinds"]
    )
    assert str(paper.artifact_id) in data["chain_ids"]  # source link intact
    assert str(ids["hypothesis"]) in data["chain_ids"]
    assert data["paper_source_url"] == "https://openalex.org/W2741809807"
    assert str(ids["accepted_validation"]) in data["hits"]
    assert str(ids["rejected_validation"]) in data["hits"]


def test_i6_rerun_is_idempotent(tmp_path):
    scout, registry, _coordinator, _calls = _scout_with_fixture_transport(tmp_path)
    source = PaperCard(
        source_url="https://openalex.org/W2741809807",
        claimed_result="researcher supplied source claim",
        requested_use=ResearchSourceUse.CITATION_ONLY,
    )
    first = scout.execute(source)
    second = scout.execute(source)
    assert first.paper is not None and second.paper is not None
    assert first.paper.artifact_id == second.paper.artifact_id
    assert registry.count("paper") == 1

    ids1 = _store_cycle(registry, first.paper.artifact_id)
    counts1 = {t: registry.count(t) for t in ("hypothesis", "factor", "experiment", "validation", "promotion")}
    ids2 = _store_cycle(registry, first.paper.artifact_id)
    assert ids1 == ids2
    assert {t: registry.count(t) for t in counts1} == counts1


def test_i6_killed_job_resumes_without_duplicate_artifacts(tmp_path):
    scout, registry, coordinator, _calls = _scout_with_fixture_transport(tmp_path)
    paper = scout.execute(
        PaperCard(
            source_url="https://openalex.org/W2741809807",
            claimed_result="researcher supplied source claim",
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
    ).paper
    assert paper is not None

    job = coordinator.submit(ResearchRole.EXPERIMENT_CONDUCTOR, detail="i6 cycle")

    def killed(_job, _cancelled):
        _store_cycle(registry, paper.artifact_id)  # artifacts written before kill
        coordinator.checkpoint(job.job_id, detail="stage=cycle_stored")
        raise RuntimeError("simulated worker kill")

    assert coordinator.run(job.job_id, killed).state is JobState.INTERRUPTED
    counts_after_kill = registry.count()

    # Fresh coordinator over the same durable ledgers = process restart.
    restarted = ResearchCoordinator(coordinator.ledgers, max_workers=1)
    resumed = next(j for j in restarted.jobs() if j.job_id == job.job_id)
    assert resumed.state is JobState.INTERRUPTED and resumed.checkpoint_detail

    def resume(_job, _cancelled):
        _store_cycle(registry, paper.artifact_id)  # replay of same stores
        return "cycle_resumed"

    done = restarted.run(job.job_id, resume)
    assert done.state is JobState.COMPLETED
    assert registry.count() == counts_after_kill  # no duplicates after resume


def test_i6_cancelled_scout_job_stores_nothing(tmp_path):
    scout, registry, coordinator, _calls = _scout_with_fixture_transport(tmp_path)
    job = scout.submit(
        PaperCard(
            source_url="https://openalex.org/W2741809807",
            claimed_result="researcher supplied source claim",
            requested_use=ResearchSourceUse.CITATION_ONLY,
        )
    )
    coordinator.cancel(job.job_id)
    run = scout.run(job.job_id)
    assert run.paper is None and run.job.state is JobState.CANCELLED
    assert registry.count("paper") == 0


@pytest.mark.parametrize("source", [_ACCEPTED_DSL, _REJECTED_DSL])
def test_i6_factor_dsl_hashes_are_versioned_and_distinct(source):
    expr = dsl.parse(source)
    assert len(dsl.canonical_hash(expr)) == 64
    assert dsl.canonical_hash(expr) != dsl.canonical_hash(dsl.parse(_REJECTED_DSL)) or source is _REJECTED_DSL
