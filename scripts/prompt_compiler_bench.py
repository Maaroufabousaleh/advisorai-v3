"""Offline PromptCompiler micro-bench (PART A, §7 prompt/routing eval).

Deterministic, no network, no provider call, $0. Measures prompt compiler
P0/P1 (#307, ``advisorai.gateway.prompt_cache.PromptCompiler``) on:

1. council packet fixtures (``frozen_packet`` + ``default_specs`` from
   ``advisorai.agents.pydantic_council``, prompts shaped exactly like
   ``scripts/run_i2_council.py::specialist_prompt``),
2. autoresearch prompts (``candidate_contract_text()`` from
   ``advisorai.research.autoresearch`` + the Campaign-1 interface appendix
   shape from ``scripts/run_autoresearch_campaign1.py``),
3. a context-budget trim audit (protected-content survival), and
4. exact-response cache hit delta on a duplicate corpus (real
   ``ExactResponseCache`` in a temp dir).

Token numbers are the compiler's documented ESTIMATE only:
``estimate_tokens`` = ``ceil(chars/4)`` (``ESTIMATE_BASIS``), never a
provider count. Deterministic quality gate: every required substring
(cutoffs, schemas, citations, packet texts) must survive compilation
100%; any miss exits non-zero.

Usage: python scripts/prompt_compiler_bench.py [--out PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from advisorai.agents.pydantic_council import default_specs, frozen_packet  # noqa: E402
from advisorai.contracts import Snapshot  # noqa: E402
from advisorai.gateway.prompt_cache import (  # noqa: E402
    COMPILER_VERSION,
    ESTIMATE_BASIS,
    ExactResponseCache,
    PromptCompiler,
    estimate_tokens,
    exact_cache_key,
)
from advisorai.ports import (  # noqa: E402
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
)
from advisorai.research.autoresearch import candidate_contract_text  # noqa: E402

ROUTE = GatewayRoute(
    provider="public-provider",
    model="public-model",
    gateway="public-direct",
    endpoint_variant="public-endpoint",
    retention_policy="public",
    training_policy="public-only",
    terms_verified=True,
    terms_reference="terms:public",
)
CUTOFF = "2026-12-11T00:00:00Z"


def _request(messages, *, prompt_version="prompt-bench-v1"):
    return GatewayRequest(
        route=ROUTE,
        messages=tuple(messages),
        prompt_version=prompt_version,
        data_class=GatewayDataClass.PUBLIC,
        invocation_mode=GatewayInvocationMode.TEXT,
    )


def specialist_prompt(role: str, source_id: str, source_family: str, origin: str, text: str) -> str:
    """Verbatim shape of scripts/run_i2_council.py::specialist_prompt."""
    return (
        f"Assess this SYNTHETIC frozen packet source for role {role}. "
        f"source_id='{source_id}', source_family='{source_family}', "
        f"origin='{origin}'. Text: {text} "
        "Return one JSON object with exactly these fields: "
        '"stance" (one of support/oppose/abstain), "claim" (one sentence about the '
        f'synthetic source), "source_family": "{source_family}", '
        f'"origin": "{origin}", "syndication_chain": [], '
        '"uncertainty": a number 0..1, "dissent": [], "unresolved": false.'
    )


def council_messages():
    snapshot = Snapshot(
        as_of=datetime(2026, 12, 11, tzinfo=UTC),
        purpose="prompt-bench-council",
        observation_ids=tuple(
            UUID(int=i + 1) for i in range(4)
        ),
    )
    packet = frozen_packet(snapshot)
    specs = default_specs(packet)
    system = (
        "You are an AdvisorAI evidence-council specialist. Cite source ids verbatim. "
        "Never invent orders, sizes, or prices. Abstain when evidence is insufficient."
    )
    schema = '[schema] {"stance": "support|oppose|abstain", "claim": str, ' \
        '"source_family": str, "origin": str, "syndication_chain": [], ' \
        '"uncertainty": 0..1, "dissent": [], "unresolved": bool}'
    cutoff = f"[cutoff] as_of={CUTOFF} exclusive; data after the cutoff is forbidden"
    negative = "[negative_evidence] no eligible month-end cutoffs -> DROP, never fabricate"
    source_refs = "[source_ref] " + ", ".join(
        f"{s.source_id} ({packet[s.source_id].source_family}/{packet[s.source_id].origin})"
        for s in specs
    )
    messages = [
        GatewayMessage(role="system", content=system),
        GatewayMessage(role="system", content=schema),
        GatewayMessage(role="user", content=cutoff),
        GatewayMessage(role="user", content=negative),
        GatewayMessage(role="user", content=source_refs),
    ]
    # Real council shape repeated per turn: system re-sent as history,
    # packet evidence re-sent as user turns, one specialist task per role.
    for _ in range(3):
        messages.append(GatewayMessage(role="assistant", content=system))
        for spec in specs:
            src = packet[spec.source_id]
            messages.append(GatewayMessage(role="user", content=src.text))
    for spec in specs:
        src = packet[spec.source_id]
        messages.append(
            GatewayMessage(
                role="user",
                content=specialist_prompt(spec.role, src.source_id, src.source_family, src.origin, src.text),
            )
        )
    messages.append(GatewayMessage(role="user", content="Give your specialist view."))
    required = [
        CUTOFF, "exclusive", "stance", "syndication_chain", "uncertainty",
        "no eligible month-end cutoffs", "venue-tape", "momentum-quant",
        "base-rate", "risk-budget",
        *[packet[s.source_id].text for s in specs],
        *[packet[s.source_id].source_family for s in specs],
    ]
    return messages, required, specs


def autoresearch_messages():
    appendix = (
        "Use the write_file tool exactly once to write /sandbox/candidate.py "
        "implementing ONE candidate. Use no other tool. Then reply with the single word done.\n"
        "score(series, calendar, idx) -> float | None where series maps ISO date "
        "strings to close prices, calendar is the ordered list of ISO date "
        "strings, and idx is the signal-date index into calendar. Constraints: "
        "import math only; pure function; no I/O, no network, no randomness, no time; "
        "return None on insufficient or invalid data."
    )
    contract = candidate_contract_text()
    system = appendix + "\n" + contract
    messages = [GatewayMessage(role="system", content=system)]
    for gen in range(3):  # system+appendix re-sent across generations
        messages.append(GatewayMessage(role="assistant", content=system))
        messages.append(
            GatewayMessage(
                role="user",
                content=f"# family: momentum_{gen}\n# hypothesis: generation-{gen} candidate",
            )
        )
    messages.append(GatewayMessage(role="user", content=f"[cutoff] dev bars <= 2022-12-31; as_of={CUTOFF}"))
    messages.append(
        GatewayMessage(role="user", content="Write /sandbox/candidate.py now. First two lines: # family: / # hypothesis:")
    )
    required = [
        "score(series, calendar, idx)", "import math only", "# family:", "# hypothesis:",
        "/sandbox/candidate.py", "2022-12-31", CUTOFF,
        "def score(series, calendar, idx) -> float | None",
        "return None on", "Forbidden patterns",
    ]
    # Every forbidden-pattern line from the real contract must survive.
    required += [ln for ln in contract.splitlines() if ln.startswith("- ")][:10]
    return messages, required


def scenario(name, messages, required, *, budget=None):
    request = _request(messages)
    raw_chars = sum(len(m.content) for m in request.messages)
    raw_est = estimate_tokens("\n".join(m.content for m in request.messages))
    compiled = PromptCompiler(context_budget_tokens=budget).compile_request(request)
    missing = [r for r in required if r not in compiled.text]
    survival = 1.0 - (len(missing) / len(required)) if required else 1.0
    return {
        "scenario": name,
        "budget_tokens": budget,
        "raw_chars": raw_chars,
        "compiled_chars": compiled.char_count,
        "raw_estimate_tokens": raw_est,
        "compiled_estimate_tokens": compiled.estimated_tokens,
        "token_estimate_reduction_pct": round(100.0 * (raw_est - compiled.estimated_tokens) / raw_est, 1) if raw_est else 0.0,
        "blocks_in": len(messages),
        "blocks_kept": compiled.kept_block_count,
        "blocks_deduplicated": len(compiled.deduplicated_block_shas),
        "blocks_dropped": len(compiled.dropped_block_shas),
        "dropped_block_shas": list(compiled.dropped_block_shas),
        "deduplicated_block_shas": list(compiled.deduplicated_block_shas),
        "over_budget": compiled.over_budget,
        "required_substrings": len(required),
        "required_survived": len(required) - len(missing),
        "survival_pct": survival * 100.0,
        "missing": missing,
    }


def trim_scenario():
    low = "LOWPRIO_EVIDENCE " + ("x " * 800)
    high = "HIGHPRIO_EVIDENCE retained citation src=venue-tape"
    messages = [
        GatewayMessage(role="system", content="rule: cite source ids"),
        GatewayMessage(role="user", content=f"[schema] {{\"stance\": str}} as_of={CUTOFF}"),
        GatewayMessage(role="user", content=f"[cutoff] exclusive {CUTOFF}"),
        GatewayMessage(role="user", content="[negative_evidence] negative evidence: no eligible cutoffs"),
        GatewayMessage(role="user", content=f"[evidence priority=0] {low}"),
        GatewayMessage(role="user", content=f"[evidence priority=10] {high}"),
        GatewayMessage(role="user", content="final task: assess"),
    ]
    required = [CUTOFF, "exclusive", '"stance"', "no eligible cutoffs", high, "final task: assess", "rule: cite source ids"]
    out = scenario("budget_trim", messages, required, budget=120)
    out["low_priority_dropped"] = len(out["dropped_block_shas"]) >= 1
    # Verify via CompiledPrompt directly (low text must be absent).
    compiled = PromptCompiler(context_budget_tokens=120).compile_request(_request(messages))
    out["low_priority_evidence_absent"] = "LOWPRIO_EVIDENCE" not in compiled.text
    out["high_priority_evidence_kept"] = high in compiled.text
    # Protected-alone-over-budget subcase: budget below protected size.
    tiny = PromptCompiler(context_budget_tokens=10).compile_request(_request(messages))
    out["tiny_budget_over_budget_flag"] = tiny.over_budget
    protected_required = [r for r in required if r != high]
    out["tiny_budget_protected_survived"] = all(r in tiny.text for r in protected_required)
    out["tiny_budget_droppable_dropped"] = "LOWPRIO_EVIDENCE" not in tiny.text and high not in tiny.text
    out["tiny_budget_dropped_count"] = len(tiny.dropped_block_shas)
    return out


def cache_scenario():
    base_messages, _, _ = council_messages()
    base = _request(base_messages)
    # Duplicates inserted BEFORE the final task: raw sha changes, compiled
    # sha is unchanged (within-kind dedup). Near-duplicate (1 char) must miss.
    insert_at = len(base_messages) - 1
    dupe_msgs = list(base_messages[:insert_at]) + [base_messages[0], base_messages[5]] + list(base_messages[insert_at:])
    dupe = _request(dupe_msgs)
    near = _request(list(base_messages[:-1]) + [GatewayMessage(role="user", content="Give your specialist view!")])
    distinct = _request(list(base_messages[:-1]) + [GatewayMessage(role="user", content="Different task: veto the trade.")])

    def keys(request, compile_on):
        compiler = PromptCompiler()
        compiled = compiler.compile_request(request) if compile_on else None
        return exact_cache_key(
            compiled_prompt_sha=compiler.cache_prompt_sha(request, compiled),
            request=request, provider=ROUTE.provider, model_id=ROUTE.model,
            compiler_version=COMPILER_VERSION if compile_on else None,
            prompt_dispatch="compiled" if compile_on else "raw",
            as_of_cutoff=CUTOFF, data_snapshot_id="prompt-bench-snapshot",
        )

    corpus = [
        ("exact_repeat", base), ("duplicate_blocks_inserted", dupe),
        ("near_duplicate_task", near), ("distinct_task", distinct),
    ]
    result = {}
    for label, compile_on in (("compile_off_raw", False), ("compile_on", True)):
        with tempfile.TemporaryDirectory() as tmp:
            cache = ExactResponseCache(Path(tmp) / "cache.jsonl")
            resp = GatewayResponse(
                request_id=base.request_id, route=ROUTE, content="answer",
                typed_payload={"ok": True}, latency_ms=1, input_tokens=10,
                output_tokens=5, estimated_cost_usd=0.0, finish_reason="stop",
                actual_provider=ROUTE.provider, actual_model=ROUTE.model,
                actual_gateway=ROUTE.gateway,
            )
            cache.put(keys(base, compile_on), request=base, response=resp)
            hits = {}
            for name, req in corpus:
                hits[name] = cache.get(keys(req, compile_on), privacy_class=req.privacy_class,
                                       data_class=req.data_class) is not None
            result[label] = {"hits": hits, "hit_count": sum(hits.values()), "corpus_size": len(corpus)}
    return result


def main() -> int:
    council_msgs, council_required, _ = council_messages()
    auto_msgs, auto_required = autoresearch_messages()
    scenarios = [
        scenario("council_packet_dedup", council_msgs, council_required),
        scenario("autoresearch_dedup", auto_msgs, auto_required),
        trim_scenario(),
    ]
    cache = cache_scenario()
    failures = []
    for s in scenarios:
        if s["survival_pct"] != 100.0:
            failures.append(f"{s['scenario']}: required survival {s['survival_pct']}% missing={s['missing'][:3]}")
    trim = scenarios[2]
    if not (trim["low_priority_evidence_absent"] and trim["high_priority_evidence_kept"]):
        failures.append("budget_trim: priority ordering wrong")
    if not (trim["tiny_budget_over_budget_flag"] and trim["tiny_budget_protected_survived"]):
        failures.append("budget_trim: protected content dropped or over_budget not flagged")
    off, on = cache["compile_off_raw"], cache["compile_on"]
    if not (on["hits"]["duplicate_blocks_inserted"] and on["hits"]["exact_repeat"]):
        failures.append(f"cache compile_on expected duplicate hits: {on['hits']}")
    if on["hits"]["distinct_task"] or on["hits"]["near_duplicate_task"]:
        failures.append("cache compile_on: distinct/near task falsely hit")
    if off["hits"]["duplicate_blocks_inserted"]:
        failures.append(f"cache compile_off expected raw duplicates to miss: {off['hits']}")
    payload = {
        "schema": "advisorai.prompt-compiler-bench/v1",
        "estimate_basis": ESTIMATE_BASIS,
        "compiler_version": COMPILER_VERSION,
        "note": "token numbers are ceil(chars/4) ESTIMATES, never provider counts; offline, $0, no network",
        "scenarios": scenarios,
        "exact_cache": cache,
        "exact_cache_hit_delta": on["hit_count"] - off["hit_count"],
        "failures": failures,
        "status": "passed" if not failures else "failed",
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "docs/plans/prompt-compiler-bench-2026-12-11.results.json")
    args = parser.parse_args()
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for s in scenarios:
        print(f"{s['scenario']}: raw_est={s['raw_estimate_tokens']} compiled_est={s['compiled_estimate_tokens']} "
              f"({s['token_estimate_reduction_pct']}% ) dedup={s['blocks_deduplicated']} dropped={s['blocks_dropped']} "
              f"survival={s['survival_pct']}% kept={s['blocks_kept']}/{s['blocks_in']}")
    print(f"exact_cache: off_hits={off['hit_count']}/{off['corpus_size']} on_hits={on['hit_count']}/{on['corpus_size']} delta={payload['exact_cache_hit_delta']:+d}")
    print(f"wrote {args.out} status={payload['status']}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
